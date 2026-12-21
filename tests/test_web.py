import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from lorekeeper.cli import make_client
from lorekeeper.config import load
from lorekeeper.indexer import Indexer
from lorekeeper.store import Store
from lorekeeper.web.server import App, make_handler


@pytest.fixture
def web(kb):
    cfg = load(str(kb))
    store = Store(cfg.db_path)
    client = make_client(cfg)
    Indexer(cfg, store, client, log=lambda m: None).run()
    app = App(cfg, store, client, token="s3cret")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", app
    srv.shutdown()


def req(url, path, body=None, token="s3cret", csrf=True):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if csrf:
        headers["X-Lorekeeper"] = "1"
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            return resp.status, resp.read().decode(), resp.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), e.headers


def test_auth(web):
    url, _ = web
    assert req(url, "/api/info", token=None)[0] == 401
    assert req(url, "/api/info", token="wrong")[0] == 401
    assert req(url, "/healthz", token=None)[0] == 200
    assert req(url, "/", token=None)[0] == 401
    import http.client
    host, port = url.removeprefix("http://").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=10)
    conn.request("GET", "/?token=s3cret")
    r = conn.getresponse()
    assert r.status == 302 and "lorekeeper_token=s3cret" in r.getheader("Set-Cookie")
    assert "HttpOnly" in r.getheader("Set-Cookie")
    assert req(url, "/api/search", {"query": "x"}, csrf=False)[0] == 403


def test_info_and_page(web):
    url, _ = web
    code, body, _ = req(url, "/api/info")
    info = json.loads(body)
    assert code == 200 and info["stats"]["docs"] >= 7
    assert {s["name"] for s in info["sources"]} == {"homelab", "git"}
    assert req(url, "/")[0] == 200
    assert req(url, "/static/app.js")[0] == 200
    assert req(url, "/static/../server.py")[0] == 404


def test_ask_streams_sse(web):
    url, _ = web
    code, body, headers = req(url, "/api/ask", {"question": "proxmox backup retention", "tags": ["homelab"]})
    assert code == 200 and headers["Content-Type"].startswith("text/event-stream")
    events = [b.split("\n") for b in body.strip().split("\n\n")]
    names = [e[0].removeprefix("event: ") for e in events]
    assert names[0] == "sources" and names[-1] == "done" and "token" in names
    sources = json.loads(events[0][1].removeprefix("data: "))
    assert sources[0]["path"] == "homelab/backup.md"
    text = "".join(json.loads(e[1][6:]) for e in events if e[0] == "event: token")
    assert "[1]" in text


def test_ask_bad_filter_is_an_sse_error(web):
    url, _ = web
    _, body, _ = req(url, "/api/ask", {"question": "x", "sources": ["nope"]})
    assert "event: error" in body and "nope" in body


def test_doc_and_search(web):
    url, _ = web
    code, body, _ = req(url, "/api/search", {"query": "chrony"})
    hits = json.loads(body)
    assert code == 200 and hits
    code, body, _ = req(url, f"/api/docs/{hits[0]['doc_id']}")
    assert code == 200 and json.loads(body)["chunks"]


def test_index_job(web):
    url, _app = web
    code, _body, _ = req(url, "/api/index", {"sources": ["homelab"]})
    assert code == 202
    for _ in range(100):
        job = json.loads(req(url, "/api/job")[1])
        if job["state"] != "running":
            break
        time.sleep(0.1)
    assert job["state"] == "done" and job["results"][0]["unchanged"] == 2
    assert req(url, "/api/index", {"sources": ["nope"]})[0] == 400


# ---------- token IP allowlist and token login off with SSO ----------
class _SsoStub:
    """Just enough of the OIDC client for the handler: nobody is signed in through it."""
    cookie = "sso_session"
    issuer = "https://sso.example.test/"

    def user(self, sid):
        return None

    def session(self, sid):
        return None


def _raw_get(url, path, headers=None):
    import http.client
    host, port = url.removeprefix("http://").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=10)
    conn.request("GET", path, headers=headers or {})
    r = conn.getresponse()
    r.read()
    return r.status, r


def test_token_ip_allowlist(web, monkeypatch):
    url, _ = web
    monkeypatch.delenv("LOREKEEPER_API_ALLOWED_IPS", raising=False)
    assert req(url, "/api/info")[0] == 200  # off by default
    monkeypatch.setenv("LOREKEEPER_API_ALLOWED_IPS", "203.0.113.0/24")  # the test client is 127.0.0.1
    assert req(url, "/api/info")[0] == 401
    monkeypatch.setenv("LOREKEEPER_API_ALLOWED_IPS", "10.0.0.0/8, 127.0.0.1")
    assert req(url, "/api/info")[0] == 200
    monkeypatch.setenv("LOREKEEPER_API_ALLOWED_IPS", "not-an-ip")  # only bad entries: nobody
    assert req(url, "/api/info")[0] == 401
    # the ?token= login refuses an address outside the list too (403, no cookie)
    monkeypatch.setenv("LOREKEEPER_API_ALLOWED_IPS", "203.0.113.0/24")
    status, r = _raw_get(url, "/?token=s3cret")
    assert status == 403 and r.getheader("Set-Cookie") is None


def test_token_allowlist_proxy_header(web, monkeypatch):
    url, _ = web
    monkeypatch.setenv("LOREKEEPER_API_ALLOWED_IPS", "198.51.100.7")
    monkeypatch.setenv("LOREKEEPER_TRUST_PROXY", "1")

    def get(xff):
        r = urllib.request.Request(url + "/api/info", headers={"Authorization": "Bearer s3cret", "X-Forwarded-For": xff})
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status
        except urllib.error.HTTPError as e:
            return e.code
    assert get("1.2.3.4, 198.51.100.7") == 200  # last entry = added by the proxy
    assert get("198.51.100.7, 1.2.3.4") == 401  # forged first entry
    monkeypatch.delenv("LOREKEEPER_TRUST_PROXY")
    assert get("1.2.3.4, 198.51.100.7") == 401  # header ignored without the option


def test_web_token_login_is_off_with_sso(web):
    url, app = web
    status, r = _raw_get(url, "/?token=s3cret")
    assert status == 302 and "lorekeeper_token=s3cret" in r.getheader("Set-Cookie")
    app.oidc = _SsoStub()
    try:
        status, r = _raw_get(url, "/?token=s3cret")
        assert status == 403 and r.getheader("Set-Cookie") is None
        # a cookie from before is not accepted any more, the Bearer header for scripts is
        assert _raw_get(url, "/api/info", {"Cookie": "lorekeeper_token=s3cret"})[0] == 401
        assert req(url, "/api/info")[0] == 200
        # the local login page shows only the SSO link, no token box
        import urllib.request as ur
        try:
            ur.urlopen(url + "/?local=1", timeout=10)
        except urllib.error.HTTPError as e:
            body = e.read().decode()
            assert e.code == 401 and "/auth/login" in body and "type=password" not in body
    finally:
        app.oidc = None
