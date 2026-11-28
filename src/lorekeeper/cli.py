"""lorekeeper command line."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from lorekeeper import __version__
from lorekeeper.config import SAMPLE, Config, load
from lorekeeper.indexer import Indexer
from lorekeeper.ollama import OllamaClient, OllamaError
from lorekeeper.rag import RAG, citation
from lorekeeper.store import Store

TTY = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def c(code: str, s: str) -> str:
    return f"\033[{code}m{s}\033[0m" if TTY else s


def make_client(cfg: Config) -> OllamaClient:
    return OllamaClient(cfg.host, cfg.chat_model, cfg.embed_model, api_key=cfg.api_key,
                        timeout=cfg.timeout, temperature=cfg.temperature, num_ctx=cfg.num_ctx,
                        keep_alive=cfg.keep_alive)


def setup(args) -> tuple[Config, Store, OllamaClient]:
    cfg = load(args.config)
    if args.host:
        cfg.host = args.host if args.host.startswith("http") else "http://" + args.host
    if args.model:
        cfg.chat_model = args.model
    if args.embed_model:
        cfg.embed_model = args.embed_model
    if args.data_dir:
        cfg.data_dir = args.data_dir
    return cfg, Store(cfg.db_path), make_client(cfg)


def log(msg: str):
    print(c("2", time.strftime("%H:%M:%S ")) + msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------- commands
def cmd_init(args) -> int:
    path = Path(args.path)
    if path.exists() and not args.force:
        print(f"{path} exists; use --force to overwrite", file=sys.stderr)
        return 2
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(SAMPLE, encoding="utf-8")
    print(f"wrote {path}; edit the sources, then: lorekeeper index")
    return 0


def cmd_index(args) -> int:
    cfg, store, client = setup(args)
    if args.rebuild:
        log("rebuilding: dropping the whole index")
        store.reset()
    results = Indexer(cfg, store, client, log=log).run(args.source or None)
    errors = sum(len(r.errors) for r in results)
    for r in results:
        for e in r.errors[:10]:
            log(c("33", f"{r.name}: {e}"))
    return 1 if errors and all(r.seen == 0 for r in results) else 0


def _filters(args) -> dict:
    return {"sources": args.source or None, "tags": args.tag or None, "kinds": args.kind or None}


def print_sources(hits) -> None:
    print(c("1", "\nSources"))
    for i, h in enumerate(hits, 1):
        where = h.url or h.path
        head = f" > {h.heading}" if h.heading else ""
        print(f"  [{i}] {c('36', h.source)} {h.path}{c('2', head)}")
        if h.url:
            print(f"      {c('2', where)}")


def cmd_ask(args) -> int:
    cfg, store, client = setup(args)
    rag = RAG(cfg, store, client)
    question = " ".join(args.question) or sys.stdin.read()
    if args.json:
        ans = rag.ask(question, k=args.k, **_filters(args))
        print(json.dumps({"question": question, "answer": ans.text, "sources": ans.citations(),
                          "stats": ans.stats}, indent=2, ensure_ascii=False))
        return 0
    hits = []
    for kind, value in rag.ask_stream(question, k=args.k, **_filters(args)):
        if kind == "hits":
            hits = value
            if not hits:
                print(c("33", "(nothing in the index matched; the model will say so)"), file=sys.stderr)
        elif kind == "token":
            print(value, end="", flush=True)
    print()
    if hits:
        print_sources(hits)
    return 0


def cmd_chat(args) -> int:
    cfg, store, client = setup(args)
    rag = RAG(cfg, store, client)
    history: list[dict] = []
    print(c("2", "lorekeeper chat - ask anything, empty line or Ctrl-D quits, /new starts over"))
    while True:
        try:
            q = input(c("1;36", "\n? "))
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        q = q.strip()
        if not q:
            return 0
        if q == "/new":
            history.clear()
            continue
        parts, hits = [], []
        try:
            for kind, value in rag.ask_stream(q, history=history, k=args.k, **_filters(args)):
                if kind == "hits":
                    hits = value
                elif kind == "token":
                    parts.append(value)
                    print(value, end="", flush=True)
        except KeyboardInterrupt:
            print(c("33", "\n(stopped)"))
        print()
        if hits:
            print_sources(hits)
        history += [{"role": "user", "content": q}, {"role": "assistant", "content": "".join(parts)}]


def cmd_search(args) -> int:
    cfg, store, client = setup(args)
    rag = RAG(cfg, store, client)
    hits = rag.retrieve(" ".join(args.query), k=args.k, **_filters(args))
    if args.json:
        print(json.dumps([citation(i, h) | {"text": h.text} for i, h in enumerate(hits, 1)],
                         indent=2, ensure_ascii=False))
        return 0
    for i, h in enumerate(hits, 1):
        head = f" > {h.heading}" if h.heading else ""
        print(c("1", f"[{i}] {h.source}: {h.path}") + c("2", f"{head}  ({h.kind}, score {h.score})"))
        text = h.text if args.full else h.text[:500] + ("…" if len(h.text) > 500 else "")
        print("    " + text.replace("\n", "\n    ") + "\n")
    return 0 if hits else 1


def cmd_sources(args) -> int:
    cfg, store, _ = setup(args)
    st = {r["source"]: r for r in store.stats()["sources"]}
    if args.json:
        print(json.dumps([{"name": s.name, "type": s.type, "tags": s.tags,
                           "location": s.url or s.path or (s.urls[:1] + s.sitemap[:1]),
                           **{k: st.get(s.name, {}).get(k, 0) for k in ("docs", "chunks")}}
                          for s in cfg.sources], indent=2))
        return 0
    if not cfg.sources:
        print("no sources; run `lorekeeper init` and edit lorekeeper.yml")
        return 1
    for s in cfg.sources:
        r = st.get(s.name, {})
        last = r.get("last")
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(last)) if last else "never"
        loc = s.url or s.path or ", ".join((s.urls + s.sitemap)[:2])
        tags = f" [{', '.join(s.tags)}]" if s.tags else ""
        print(f"{c('1', s.name):<30} {s.type:<6} {r.get('docs', 0):>6} docs {r.get('chunks', 0):>7} chunks"
              f"  indexed {when}{tags}\n    {c('2', loc)}")
    orphans = set(st) - {s.name for s in cfg.sources}
    for o in sorted(orphans):
        print(c("33", f"{o}: in the index but not in the config (lorekeeper forget {o})"))
    return 0


def cmd_stats(args) -> int:
    _, store, _ = setup(args)
    st = store.stats()
    if args.json:
        print(json.dumps(st, indent=2))
        return 0
    print(f"{st['docs']} documents, {st['chunks']} chunks, {st['db_bytes'] / 1e6:.1f} MB")
    print(f"embedding model: {st['embed_model'] or '-'} ({st['embed_dim']} dims)")
    for k, n in st["kinds"].items():
        print(f"  {k or '?':<12} {n}")
    return 0


def cmd_forget(args) -> int:
    _, store, _ = setup(args)
    for name in args.source:
        n = store.forget_source(name)
        print(f"{name}: removed {n} documents from the index")
    return 0


def cmd_doctor(args) -> int:
    ok = True

    def line(good: bool, msg: str):
        nonlocal ok
        ok &= good
        print(("  " + c("32", "ok  ") if good else "  " + c("31", "FAIL")) + " " + msg)

    try:
        cfg, store, client = setup(args)
        line(True, f"config: {cfg.path or '(none, defaults)'} with {len(cfg.sources)} sources")
    except Exception as exc:   # noqa: BLE001
        line(False, f"config: {exc}")
        return 2
    line(True, f"index: {cfg.db_path}")
    try:
        import sqlite3
        sqlite3.connect(":memory:").execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        line(True, f"SQLite {sqlite3.sqlite_version} with FTS5")
    except Exception as exc:   # noqa: BLE001
        line(False, f"SQLite FTS5 missing ({exc}); keyword search is off")
    try:
        v = client.version()
        line(True, f"Ollama {v} at {cfg.host}")
        names = client.models()
        for m, role in ((cfg.chat_model, "chat"), (cfg.embed_model, "embed")):
            line(client.has(names, m), f"{role} model {m}" + ("" if client.has(names, m) else f" (ollama pull {m})"))
        if client.has(names, cfg.embed_model):
            t = time.monotonic()
            vec = client.embed(["hello lorekeeper"])[0]
            line(True, f"embedding: {len(vec)} dims in {time.monotonic() - t:.2f}s")
            have = store.get_meta("embed_model")
            if have and have != cfg.embed_model:
                line(False, f"index was built with {have}; run lorekeeper index --rebuild")
    except (OllamaError, Exception) as exc:   # noqa: BLE001
        line(False, f"Ollama at {cfg.host}: {exc}")
    try:
        from pypdf import PdfReader  # noqa: F401
        line(True, "PDF support (pypdf)")
    except ImportError:
        print("  " + c("33", "warn") + " no PDF support: pip install 'lorekeeper[pdf]'")
    for s in cfg.sources:
        if s.type in ("dir", "repos"):
            line(s.local_path.is_dir(), f"source {s.name}: {s.local_path}")
    return 0 if ok else 1


def cmd_serve(args) -> int:
    from lorekeeper.web.server import serve
    cfg, store, client = setup(args)
    return serve(cfg, store, client, bind=args.bind, port=args.port, open_browser=args.open,
                 reindex_every=args.reindex_every, no_auth=args.no_auth)


# ---------------------------------------------------------------------------- parser
def parse_duration(s: str) -> int:
    if not s:
        return 0
    unit = s[-1].lower()
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}.get(unit)
    return int(float(s[:-1]) * mult) if mult else int(s)


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    g = common.add_argument_group("global")
    g.add_argument("-c", "--config", help="lorekeeper.yml (default: $LOREKEEPER_CONFIG, ./lorekeeper.yml, ~/.config/lorekeeper/)")
    g.add_argument("--host", help="Ollama URL (default: config, $OLLAMA_HOST, http://localhost:11434)")
    g.add_argument("--model", help="chat model")
    g.add_argument("--embed-model", help="embedding model")
    g.add_argument("--data-dir", help="where index.db and git clones live")

    filt = argparse.ArgumentParser(add_help=False)
    f = filt.add_argument_group("filters")
    f.add_argument("-s", "--source", action="append", help="only this source (repeatable)")
    f.add_argument("-t", "--tag", action="append", help="only sources with this tag (repeatable)")
    f.add_argument("--kind", action="append",
                   help="only this kind: markdown, asciidoc, html, pdf, ansible, helm, kubernetes, code ...")
    f.add_argument("-k", type=int, default=None, help="number of passages (default: config top_k)")

    p = argparse.ArgumentParser(prog="lorekeeper", description="Private AI knowledge base on a local Ollama model.")
    p.add_argument("--version", action="version", version=f"lorekeeper {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="write a sample lorekeeper.yml")
    s.add_argument("path", nargs="?", default="lorekeeper.yml")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("index", parents=[common], help="index all (or some) sources; only changes are embedded")
    s.add_argument("-s", "--source", action="append", help="only this source (repeatable)")
    s.add_argument("--rebuild", action="store_true", help="drop the index first (after changing the embed model)")
    s.set_defaults(func=cmd_index)

    s = sub.add_parser("ask", parents=[common, filt], help="ask a question")
    s.add_argument("question", nargs="*", help="the question (or stdin)")
    s.add_argument("--json", action="store_true", help="answer and sources as JSON")
    s.set_defaults(func=cmd_ask)

    s = sub.add_parser("chat", parents=[common, filt], help="interactive chat with follow-up questions")
    s.set_defaults(func=cmd_chat)

    s = sub.add_parser("search", parents=[common, filt], help="show the passages a question finds, no model")
    s.add_argument("query", nargs="+")
    s.add_argument("--full", action="store_true", help="whole passages")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("sources", parents=[common], help="list sources and what is indexed")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_sources)

    s = sub.add_parser("stats", parents=[common], help="index size and contents")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_stats)

    s = sub.add_parser("forget", parents=[common], help="remove a source from the index")
    s.add_argument("source", nargs="+")
    s.set_defaults(func=cmd_forget)

    s = sub.add_parser("doctor", parents=[common], help="check Ollama, models, config and sources")
    s.set_defaults(func=cmd_doctor)

    s = sub.add_parser("serve", parents=[common], help="web UI (default http://127.0.0.1:8770)")
    s.add_argument("--bind", default=os.environ.get("LOREKEEPER_BIND", "127.0.0.1"))
    s.add_argument("--port", type=int, default=int(os.environ.get("LOREKEEPER_PORT", "8770")))
    s.add_argument("--open", action="store_true", help="open a browser")
    s.add_argument("--reindex-every", type=parse_duration, default=parse_duration(os.environ.get("LOREKEEPER_REINDEX_EVERY", "")),
                   help="re-index all sources this often, e.g. 6h (default: only by hand)")
    s.add_argument("--no-auth", action="store_true", help="allow a non-local bind without LOREKEEPER_WEB_TOKEN")
    s.set_defaults(func=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except KeyboardInterrupt:
        return 130
    except (OllamaError, RuntimeError, KeyError, ValueError, FileNotFoundError) as exc:
        msg = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
        print(c("31", f"lorekeeper: {msg}"), file=sys.stderr)
        return 2
