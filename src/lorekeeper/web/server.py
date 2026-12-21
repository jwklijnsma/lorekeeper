"""`lorekeeper serve`: a small web UI and JSON API on the standard library.

Auth: set LOREKEEPER_WEB_TOKEN. The browser opens /?token=<token> once and gets a cookie;
API clients send `Authorization: Bearer <token>`. Binding to anything but localhost
without a token is refused (unless --no-auth). POSTs need the header `X-Lorekeeper: 1`,
which a cross-site form cannot set.
"""

from __future__ import annotations

import hmac
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
import traceback
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlparse

import requests

from lorekeeper import __version__
from lorekeeper.config import Config
from lorekeeper.indexer import Indexer
from lorekeeper.ollama import OllamaClient, OllamaError
from lorekeeper.rag import RAG, citation
from lorekeeper.store import Store
from lorekeeper.web import netacl
from lorekeeper.web.oidc import OIDC, OIDCError

LOCAL = {"127.0.0.1", "::1", "localhost"}
COOKIE = "lorekeeper_token"


class Job:
    def __init__(self, sources: list[str] | None, rebuild: bool):
        self.id = secrets.token_hex(4)
        self.sources, self.rebuild = sources, rebuild
        self.state = "running"
        self.started = time.time()
        self.finished: float | None = None
        self.log: list[str] = []
        self.results: list[dict] = []
        self.cancel = threading.Event()

    def add(self, msg: str):
        line = time.strftime("%H:%M:%S ") + msg
        self.log.append(line)
        del self.log[:-500]
        print(line, file=sys.stderr, flush=True)

    def to_dict(self) -> dict:
        return {"id": self.id, "state": self.state, "sources": self.sources, "rebuild": self.rebuild,
                "started": self.started, "finished": self.finished, "log": self.log[-200:],
                "results": self.results}


class App:
    def __init__(self, cfg: Config, store: Store, client: OllamaClient, token: str):
        self.cfg, self.store, self.client, self.token = cfg, store, client, token
        self.rag = RAG(cfg, store, client)
        self.job: Job | None = None
        self.lock = threading.Lock()

    def start_index(self, sources: list[str] | None = None, rebuild: bool = False) -> Job:
        with self.lock:
            if self.job and self.job.state == "running":
                raise RuntimeError("an index run is already going")
            for s in sources or []:
                self.cfg.source(s)
            job = self.job = Job(sources, rebuild)

        def run():
            try:
                if rebuild:
                    job.add("rebuilding: dropping the whole index")
                    self.store.reset()
                res = Indexer(self.cfg, self.store, self.client, log=job.add,
                              cancelled=job.cancel.is_set).run(sources)
                job.results = [r.__dict__ for r in res]
                job.state = "cancelled" if job.cancel.is_set() else "done"
            except Exception as exc:   # noqa: BLE001
                job.add(f"failed: {exc}")
                job.state = "failed"
            finally:
                job.finished = time.time()
                self.store.close()

        threading.Thread(target=run, name="lorekeeper-index", daemon=True).start()
        return job

    def info(self) -> dict:
        st = self.store.stats()
        per = {r["source"]: r for r in st["sources"]}
        try:
            names = self.client.models()
            ollama = {"ok": True, "chat": OllamaClient.has(names, self.cfg.chat_model),
                      "embed": OllamaClient.has(names, self.cfg.embed_model)}
        except Exception as exc:   # noqa: BLE001
            ollama = {"ok": False, "error": str(exc)}
        kinds_by_source = {}
        for r in self.store.db.execute("SELECT source, kind, COUNT(*) n FROM docs GROUP BY source, kind"):
            kinds_by_source.setdefault(r["source"], {})[r["kind"]] = r["n"]
        return {
            "version": __version__, "host": self.cfg.host, "chat_model": self.cfg.chat_model,
            "embed_model": self.cfg.embed_model, "ollama": ollama,
            "stats": {k: st[k] for k in ("docs", "chunks", "kinds", "db_bytes", "embed_model")},
            "sources": [{"name": s.name, "type": s.type, "tags": s.tags,
                         "location": s.url or s.path or ", ".join((s.urls + s.sitemap)[:2]),
                         "docs": per.get(s.name, {}).get("docs", 0),
                         "chunks": per.get(s.name, {}).get("chunks", 0),
                         "indexed": float(self.store.get_meta(f"indexed:{s.name}") or 0) or None,
                         "kinds": kinds_by_source.get(s.name, {})}
                        for s in self.cfg.sources],
            "tags": sorted({t for s in self.cfg.sources for t in s.tags}),
            "job": self.job.to_dict() if self.job else None,
        }


def make_handler(app: App):
    static = resources.files("lorekeeper.web") / "static"

    class Handler(BaseHTTPRequestHandler):
        server_version = f"lorekeeper/{__version__}"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *a):   # quiet, except errors
            if os.environ.get("LOREKEEPER_ACCESS_LOG"):
                super().log_message(fmt, *a)

        # -- helpers ----------------------------------------------------------
        def _authed(self) -> bool:
            if self._oidc_user():
                return True
            if not app.token:
                return getattr(app, "oidc", None) is None   # SSO only: no token to fall back on
            h = self.headers.get("Authorization", "")
            if h.startswith("Bearer ") and hmac.compare_digest(h[7:].strip(), app.token):
                return self._ip_ok()
            if self._sso_on():  # the cookie belongs to the token login of the web page, which is off with SSO
                return False
            ck = SimpleCookie(self.headers.get("Cookie", ""))
            return COOKIE in ck and hmac.compare_digest(ck[COOKIE].value, app.token) and self._ip_ok()

        def _sso_on(self) -> bool:
            """Single sign-on (OIDC) is set up: the web page then offers only SSO; scripts keep `Authorization: Bearer`."""
            return getattr(app, "oidc", None) is not None

        def _ip_ok(self) -> bool:
            """Token requests only from LOREKEEPER_API_ALLOWED_IPS (empty = anywhere); see netacl.py."""
            return netacl.ip_allowed(netacl.client_ip(self.client_address[0], self.headers))

        # -- single sign-on (optional OIDC, see oidc.py) -------------------------
        def _sid(self) -> str | None:
            oidc = getattr(app, "oidc", None)
            if oidc is None:
                return None
            ck = SimpleCookie(self.headers.get("Cookie", ""))
            return ck[oidc.cookie].value if oidc.cookie in ck else None

        def _oidc_user(self) -> str | None:
            oidc = getattr(app, "oidc", None)
            return oidc.user(self._sid()) if oidc is not None else None

        def _auth_route(self, path: str, qs: dict):
            oidc = getattr(app, "oidc", None)
            if oidc is None:
                return self._send(404, b"single sign-on is not configured", "text/plain")
            try:
                if path == "/auth/login":
                    nxt = (qs.get("next") or ["/"])[0]
                    return self._send(302, b"", "text/plain", {"Location": oidc.login_url(nxt)})
                if path == "/auth/callback":
                    sid, nxt = oidc.callback({k: v[0] for k, v in qs.items()})
                    return self._send(302, b"", "text/plain",
                                      {"Location": nxt, "Set-Cookie": oidc.cookie_header(sid)})
                where = oidc.logout(self._sid())
                return self._send(302, b"", "text/plain",
                                  {"Location": where, "Set-Cookie": oidc.cookie_header("", 0)})
            except OIDCError as exc:
                return self._send(403, f"login failed: {exc}\n".encode(), "text/plain; charset=utf-8")
            except (requests.RequestException, ValueError, KeyError):   # provider down or garbage
                return self._send(502, b"login failed: the identity provider did not answer\n",
                                  "text/plain; charset=utf-8")

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, code: int, data) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False, default=str).encode(), "application/json")

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 2_000_000:
                raise ValueError("request too large")
            raw = self.rfile.read(n) if n else b"{}"
            data = json.loads(raw or b"{}")
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            return data

        # -- routes -----------------------------------------------------------
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            u = urlparse(self.path)
            qs = parse_qs(u.query)
            try:
                if u.path in ("/auth/login", "/auth/callback", "/auth/logout"):
                    return self._auth_route(u.path, qs)
                if u.path in ("/", "/index.html"):
                    tok = (qs.get("token") or [""])[0]
                    if app.token and tok:
                        if self._sso_on():
                            return self._send(403, b"token login is off while single sign-on is on", "text/plain")
                        if hmac.compare_digest(tok, app.token):
                            if not self._ip_ok():
                                return self._send(403, b"the access token may not be used from your IP address", "text/plain")
                            return self._send(302, b"", "text/plain", {
                                "Location": "/",
                                "Set-Cookie": f"{COOKIE}={app.token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000"})
                        return self._send(401, b"wrong token", "text/plain")
                    if not self._authed():
                        if getattr(app, "oidc", None) is not None and "local" not in qs:
                            return self._send(302, b"", "text/plain", {"Location": "/auth/login"})
                        page = LOGIN_SSO if self._sso_on() else LOGIN
                        return self._send(401, page.encode(), "text/html; charset=utf-8")
                    return self._send(200, (static / "index.html").read_bytes(), "text/html; charset=utf-8")
                if u.path.startswith("/static/"):
                    name = u.path[len("/static/"):]
                    if not re.fullmatch(r"[\w.-]+", name):
                        return self._send(404, b"not found", "text/plain")
                    f = static / name
                    if not f.is_file():
                        return self._send(404, b"not found", "text/plain")
                    ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
                    return self._send(200, f.read_bytes(), ctype, {"Cache-Control": "no-cache"})
                if u.path == "/healthz":
                    return self._json(200, {"ok": True, "version": __version__})
                if not u.path.startswith("/api/"):
                    return self._send(404, b"not found", "text/plain")
                if not self._authed():
                    return self._json(401, {"error": "unauthorized: set Authorization: Bearer <LOREKEEPER_WEB_TOKEN>"})
                if u.path == "/api/info":
                    return self._json(200, app.info())
                if u.path == "/api/job":
                    return self._json(200, app.job.to_dict() if app.job else None)
                m = re.fullmatch(r"/api/docs/(\d+)", u.path)
                if m:
                    d = app.store.doc(int(m.group(1)))
                    return self._json(200 if d else 404, d or {"error": "no such document"})
                return self._json(404, {"error": "not found"})
            except Exception as exc:   # noqa: BLE001
                traceback.print_exc()
                return self._json(500, {"error": str(exc)})

        def do_POST(self):
            u = urlparse(self.path)
            if not self._authed():
                return self._json(401, {"error": "unauthorized"})
            if self.headers.get("X-Lorekeeper") != "1":
                return self._json(403, {"error": "missing X-Lorekeeper: 1 header"})
            try:
                body = self._body()
            except (ValueError, json.JSONDecodeError) as exc:
                return self._json(400, {"error": str(exc)})
            try:
                if u.path == "/api/ask":
                    return self._ask(body)
                if u.path == "/api/search":
                    hits = app.rag.retrieve(str(body.get("query", "")), **_filters(body))
                    return self._json(200, [citation(i, h) | {"text": h.text} for i, h in enumerate(hits, 1)])
                if u.path == "/api/index":
                    job = app.start_index(body.get("sources") or None, bool(body.get("rebuild")))
                    return self._json(202, job.to_dict())
                if u.path == "/api/job/cancel":
                    if app.job and app.job.state == "running":
                        app.job.cancel.set()
                    return self._json(200, app.job.to_dict() if app.job else None)
                return self._json(404, {"error": "not found"})
            except (KeyError, RuntimeError, OllamaError, ValueError) as exc:
                msg = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
                return self._json(409 if "already" in str(msg) else 400, {"error": str(msg)})
            except Exception as exc:   # noqa: BLE001
                traceback.print_exc()
                return self._json(500, {"error": str(exc)})

        def _ask(self, body: dict):
            question = str(body.get("question", "")).strip()
            if not question:
                return self._json(400, {"error": "empty question"})
            history = [m for m in body.get("history") or [] if isinstance(m, dict)]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

            def event(name: str, data) -> None:
                payload = json.dumps(data, ensure_ascii=False, default=str)
                self.wfile.write(f"event: {name}\ndata: {payload}\n\n".encode())
                self.wfile.flush()

            started = time.monotonic()
            try:
                for kind, value in app.rag.ask_stream(question, history=history, **_filters(body)):
                    if kind == "hits":
                        event("sources", [citation(i, h) for i, h in enumerate(value, 1)])
                    elif kind == "token":
                        event("token", value)
                    else:
                        event("done", {**(value or {}), "seconds": round(time.monotonic() - started, 1)})
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as exc:   # noqa: BLE001
                msg = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
                try:
                    event("error", {"error": str(msg)})
                except OSError:
                    pass

    return Handler


def _filters(body: dict) -> dict:
    def lst(key):
        v = body.get(key)
        if isinstance(v, str):
            v = [v]
        return [str(x) for x in v if x] if v else None
    k = body.get("k")
    return {"sources": lst("sources"), "tags": lst("tags"), "kinds": lst("kinds"),
            "k": int(k) if k else None}


LOGIN = """<!doctype html><meta charset=utf-8><title>lorekeeper</title>
<style>body{font:15px system-ui;display:grid;place-items:center;height:100vh;margin:0;background:#111;color:#ddd}
form{display:flex;gap:8px}input{padding:8px;border-radius:6px;border:1px solid #444;background:#222;color:#eee;width:280px}
button{padding:8px 14px;border-radius:6px;border:0;background:#c33;color:#fff}</style>
<form method=get action="/"><input name=token type=password placeholder="access token" autofocus>
<button>Open</button></form>"""

# With single sign-on on, the token box is gone: only the way in through the provider.
LOGIN_SSO = LOGIN.split("<form")[0] + """<a href="/auth/login" style="padding:8px 14px;border-radius:6px;background:#c33;color:#fff;text-decoration:none">Sign in with single sign-on</a>"""


def serve(cfg: Config, store: Store, client: OllamaClient, *, bind: str = "127.0.0.1", port: int = 8770,
          open_browser: bool = False, reindex_every: int = 0, no_auth: bool = False) -> int:
    token = os.environ.get("LOREKEEPER_WEB_TOKEN", "")
    try:
        oidc = OIDC.from_env("LOREKEEPER", "lorekeeper_session")
    except (OIDCError, OSError) as exc:
        print(f"error: single sign-on: {exc}", file=sys.stderr)
        return 2
    if bind not in LOCAL and not token and not no_auth and not oidc:
        print(f"lorekeeper: refusing to listen on {bind} without LOREKEEPER_WEB_TOKEN (or pass --no-auth)",
              file=sys.stderr)
        return 2
    app = App(cfg, store, client, token)
    app.oidc = oidc
    if oidc:
        print(f"single sign-on: {oidc.issuer} (login at {oidc.public_url}/auth/login)", file=sys.stderr)
    httpd = ThreadingHTTPServer((bind, port), make_handler(app))
    httpd.daemon_threads = True
    url = f"http://{'localhost' if bind in LOCAL or bind == '0.0.0.0' else bind}:{port}/"
    print(f"lorekeeper {__version__} on {url}{'?token=…' if token else ''}  "
          f"(chat {cfg.chat_model}, embed {cfg.embed_model} at {cfg.host})", file=sys.stderr, flush=True)
    if reindex_every:
        def loop():
            while True:
                time.sleep(reindex_every)
                try:
                    app.start_index()
                except RuntimeError:
                    pass
        threading.Thread(target=loop, name="lorekeeper-reindex", daemon=True).start()
        print(f"re-indexing every {reindex_every}s", file=sys.stderr)
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url + (f"?token={token}" if token else ""))).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("stopping", file=sys.stderr)
        if app.job and app.job.state == "running":
            app.job.cancel.set()
    finally:
        httpd.server_close()
    return 0
