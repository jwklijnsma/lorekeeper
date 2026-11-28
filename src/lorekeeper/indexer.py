"""Index sources: only new and changed files are embedded again; deleted files are dropped."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from lorekeeper.chunk import chunk
from lorekeeper.config import Config, Source
from lorekeeper.extract import extract
from lorekeeper.ollama import OllamaClient
from lorekeeper.sources import SourceError, SourceFile, helm_roots, iter_files
from lorekeeper.store import Store


@dataclass
class SourceResult:
    name: str
    seen: int = 0
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0
    skipped: int = 0
    chunks: int = 0
    seconds: float = 0.0
    errors: list[str] = field(default_factory=list)

    def line(self) -> str:
        s = (f"{self.name}: {self.seen} files, {self.added} new, {self.updated} changed, "
             f"{self.removed} removed, {self.unchanged} unchanged, {self.chunks} chunks embedded "
             f"in {self.seconds:.0f}s")
        if self.skipped:
            s += f", {self.skipped} skipped"
        if self.errors:
            s += f", {len(self.errors)} errors"
        return s


def context_line(source: str, path: str, title: str, heading: str) -> str:
    """What the embedding sees in front of every chunk, so a bare code block still
    carries where it came from."""
    parts = [f"{source}: {path}"]
    if title and title not in path:
        parts.append(title)
    if heading and heading != title:
        parts.append(heading)
    return " | ".join(parts)


class Indexer:
    def __init__(self, cfg: Config, store: Store, client: OllamaClient,
                 log: Callable[[str], None] = print, cancelled: Callable[[], bool] = lambda: False):
        self.cfg, self.store, self.client, self.log = cfg, store, client, log
        self.cancelled = cancelled
        self._checked = False

    def _embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        b = max(1, self.cfg.embed_batch)
        for i in range(0, len(texts), b):
            out += self.client.embed(texts[i:i + b])
        if out and not self._checked:
            self.store.check_embedder(self.client.embed_model, len(out[0]))
            self._checked = True
        return out

    def run(self, names: list[str] | None = None) -> list[SourceResult]:
        sources = [self.cfg.source(n) for n in names] if names else [s for s in self.cfg.sources if s.enabled]
        if not sources:
            raise RuntimeError("no sources configured: add some to lorekeeper.yml (lorekeeper init writes an example)")
        return [self.index_source(s) for s in sources if not self.cancelled()]

    def index_source(self, src: Source) -> SourceResult:
        res = SourceResult(src.name)
        start = time.monotonic()
        known = self.store.doc_hashes(src.name)
        seen: set[str] = set()
        try:
            files: list[SourceFile] = list(iter_files(src, self.cfg.data, self.log))
        except (SourceError, OSError) as exc:
            res.errors.append(str(exc))
            self.log(f"{src.name}: {exc} (index left as it was)")
            res.seconds = time.monotonic() - start
            return res
        roots = helm_roots([f.rel for f in files])
        total = len(files)
        self.log(f"{src.name}: {total} files to check")
        last_report = time.monotonic()
        complete = True
        for n, f in enumerate(files, 1):
            if self.cancelled():
                res.errors.append("cancelled")
                complete = False
                break
            res.seen += 1
            seen.add(f.rel)
            try:
                data = f.read()
            except Exception as exc:   # noqa: BLE001 - one bad file must not stop the run
                res.errors.append(f"{f.rel}: {exc}")
                continue
            digest = hashlib.sha1(data).hexdigest()
            if known.get(f.rel) == digest:
                res.unchanged += 1
                continue
            try:
                ex = extract(f.rel, data, roots, content_type=f.meta.get("content_type", f.content_type))
            except RuntimeError as exc:
                res.skipped += 1
                res.errors.append(f"{f.rel}: {exc}")
                continue
            if ex is None:
                res.skipped += 1
                continue
            pieces = chunk(ex.text, ex.kind, self.cfg.chunk_size, self.cfg.chunk_overlap)
            if not pieces:
                res.skipped += 1
                continue
            ctx = [context_line(src.name, f.rel, ex.title, c.heading) for c in pieces]
            try:
                vecs = self._embed([f"{h}\n\n{c.text}" for h, c in zip(ctx, pieces)])
            except RuntimeError as exc:
                if "Rebuild it" in str(exc):
                    raise
                res.errors.append(f"{f.rel}: {exc}")
                self.log(f"{src.name}: {f.rel}: {exc}")
                if "cannot reach" in str(exc) or "not found" in str(exc):
                    complete = False
                    break
                continue
            self.store.replace_doc(src.name, f.rel, title=ex.title, kind=ex.kind, url=f.url, hash=digest,
                                   size=len(data), chunks=[(c.heading, c.text) for c in pieces],
                                   vectors=vecs)
            res.chunks += len(pieces)
            if f.rel in known:
                res.updated += 1
            else:
                res.added += 1
            if time.monotonic() - last_report > 5:
                self.log(f"{src.name}: {n}/{total} files, {res.chunks} chunks")
                last_report = time.monotonic()
        if complete:   # only a full pass knows which files are really gone
            gone = [p for p in known if p not in seen]
            self.store.delete_docs(src.name, gone)
            res.removed = len(gone)
        if complete:
            self.store.set_meta(f"indexed:{src.name}", str(time.time()))
        res.seconds = time.monotonic() - start
        self.log(res.line())
        return res
