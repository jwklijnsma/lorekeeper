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
