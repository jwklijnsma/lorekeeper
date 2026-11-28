"""Retrieve chunks for a question and have the local model answer from them, with citations."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from lorekeeper.config import Config
from lorekeeper.ollama import OllamaClient
from lorekeeper.store import Hit, Store

SYSTEM = """\
You are lorekeeper, a private assistant for an infrastructure engineer. You answer questions
using ONLY the numbered context passages from their own knowledge base: OpenShift and Red Hat
documentation, knowledge base articles, git repositories, Ansible playbooks, Helm charts and
homelab notes.

Rules:
- Base every statement on the passages. Cite them inline as [1], [2] right after the claim.
- If the passages do not contain the answer, say so plainly and say what is missing. Do not
  fill gaps from general knowledge unless you clearly mark it as "General knowledge (not in
  your documents): ...".
- Prefer concrete commands, file paths, variable names and YAML from the passages; put
  them in fenced code blocks with a language tag.
- When passages disagree (for example two OpenShift versions), point out the difference.
- Answer in the language of the question. Be concise; use short lists where that helps.
"""

MAX_CONTEXT_CHARS = 24000


@dataclass
class Answer:
    question: str
    text: str = ""
    hits: list[Hit] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    def citations(self) -> list[dict]:
        return [citation(i, h) for i, h in enumerate(self.hits, 1)]


def citation(n: int, h: Hit) -> dict:
    return {"n": n, "source": h.source, "path": h.path, "title": h.title, "heading": h.heading,
            "kind": h.kind, "url": h.url, "doc_id": h.doc_id, "chunk_id": h.chunk_id,
            "score": h.score, "snippet": h.text[:400]}


def resolve_filters(cfg: Config, sources: list[str] | None, tags: list[str] | None) -> list[str] | None:
    names = set(sources or [])
    for name in names:
        cfg.source(name)   # raises a clear error for typos
    if tags:
        tagged = {s.name for s in cfg.sources if set(s.tags) & set(tags)}
        if not tagged:
            raise KeyError(f"no source has the tag(s) {', '.join(tags)}")
        names = (names & tagged) if names else tagged
    return sorted(names) or None


def format_context(hits: list[Hit]) -> str:
    blocks, used = [], 0
    for i, h in enumerate(hits, 1):
        where = f"{h.source}: {h.path}"
        if h.heading:
            where += f" ({h.heading})"
        block = f"[{i}] {where}\nkind: {h.kind}\n{h.text}"
        if used + len(block) > MAX_CONTEXT_CHARS:
            block = block[: max(0, MAX_CONTEXT_CHARS - used)]
        blocks.append(block)
        used += len(block)
        if used >= MAX_CONTEXT_CHARS:
            break
    return "\n\n---\n\n".join(blocks)


class RAG:
    def __init__(self, cfg: Config, store: Store, client: OllamaClient):
        self.cfg, self.store, self.client = cfg, store, client

    def retrieve(self, question: str, *, history: list[dict] | None = None, k: int | None = None,
                 sources: list[str] | None = None, tags: list[str] | None = None,
                 kinds: list[str] | None = None) -> list[Hit]:
        # A follow-up ("and on 4.16?") means little on its own: search with the previous
        # question in front of it.
        query = question
        if history:
            prev = [m["content"] for m in history if m.get("role") == "user"][-1:]
            if prev and len(question) < 120:
                query = prev[0] + "\n" + question
        names = resolve_filters(self.cfg, sources, tags)
        qvec = self.client.embed([query], query=True)[0]
        return self.store.search(query, qvec, k=k or self.cfg.top_k, candidates=self.cfg.candidates,
                                 max_per_doc=self.cfg.max_per_doc, sources=names, kinds=kinds)

    def messages(self, question: str, hits: list[Hit], history: list[dict] | None = None) -> list[dict]:
        msgs = [{"role": "system", "content": SYSTEM}]
        for m in (history or [])[-6:]:
            if m.get("role") in ("user", "assistant") and m.get("content"):
                msgs.append({"role": m["role"], "content": str(m["content"])[:4000]})
        if hits:
            ctx = format_context(hits)
            user = f"Context passages:\n\n{ctx}\n\n---\n\nQuestion: {question}"
        else:
            user = (f"No passages in the knowledge base matched this question.\n\nQuestion: {question}\n\n"
                    "Say that the knowledge base has nothing on it.")
        msgs.append({"role": "user", "content": user})
        return msgs

    def ask_stream(self, question: str, **kw) -> Iterator[tuple[str, object]]:
        """Yields ("hits", [Hit]), then ("token", str) pieces, then ("done", stats)."""
        history = kw.pop("history", None)
        hits = self.retrieve(question, history=history, **kw)
        yield "hits", hits
        for piece in self.client.chat_stream(self.messages(question, hits, history)):
            yield "token", piece
        yield "done", self.client.last_stats

    def ask(self, question: str, **kw) -> Answer:
        ans = Answer(question)
        parts = []
        for kind, value in self.ask_stream(question, **kw):
            if kind == "hits":
                ans.hits = value  # type: ignore[assignment]
            elif kind == "token":
                parts.append(value)
            else:
                ans.stats = value  # type: ignore[assignment]
        ans.text = "".join(parts)  # type: ignore[arg-type]
        return ans
