"""A fake Ollama for the tests: hashed bag-of-words embeddings, a chat that cites [1]."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DIM = 64


def embed(text: str) -> list[float]:
    v = [0.0] * DIM
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in ("search_document", "search_query"):
            continue
        h = int(hashlib.md5(w.encode()).hexdigest(), 16)
        v[h % DIM] += 1.0
    return v


class Handler(BaseHTTPRequestHandler):
    calls: list[dict] = []

    def log_message(self, *a):
        pass

    def _json(self, data, code=200):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/version":
            return self._json({"version": "0.99.0-mock"})
        if self.path == "/api/tags":
            return self._json({"models": [{"name": "mock-chat:latest"}, {"name": "mock-embed:latest"}]})
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        Handler.calls.append({"path": self.path, "body": body})
        if self.path == "/api/embed":
            texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
            return self._json({"embeddings": [embed(t) for t in texts]})
        if self.path == "/api/chat":
            user = body["messages"][-1]["content"]
            m = re.search(r"^\[1\] (\S+): (\S+)", user, re.MULTILINE)
            reply = (f"Based on {m.group(2)} [1]." if m else "The knowledge base has nothing on that.")
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            for word in reply.split(" "):
                self.wfile.write(json.dumps({"message": {"content": word + " "}, "done": False}).encode() + b"\n")
            self.wfile.write(json.dumps({"message": {"content": ""}, "done": True,
                                         "eval_count": 5, "eval_duration": 1_000_000}).encode() + b"\n")
            return
        self._json({"error": "not found"}, 404)


def start() -> tuple[str, ThreadingHTTPServer]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}", srv


if __name__ == "__main__":   # the docker workflow's smoke test runs this on the host
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 11434
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"mock Ollama on :{port}", flush=True)
    srv.serve_forever()
