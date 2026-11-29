"""OllamaClient against an OpenAI-compatible gateway (LiteLLM): host ending in /v1."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from lorekeeper.ollama import OllamaClient, OllamaError


class _Gateway(BaseHTTPRequestHandler):
    calls: list = []

    def log_message(self, *args):
        pass

    def _json(self, code: int, body: dict):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer sk-test":
            return self._json(401, {"error": {"message": "bad key"}})
        self._json(200, {"data": [{"id": "qwen3:30b-a3b"}, {"id": "nomic-embed-text"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Gateway.calls.append((self.path, body))
        if self.headers.get("Authorization") != "Bearer sk-test":
            return self._json(401, {"error": {"message": "bad key"}})
        if self.path == "/v1/embeddings":
            # deliberately out of order: the client must sort by index
            rows = [{"index": i, "embedding": [float(i), 1.0]} for i in range(len(body["input"]))]
            return self._json(200, {"data": list(reversed(rows))})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for piece in ("Lore", "keeper"):
            chunk = {"choices": [{"delta": {"content": piece}, "finish_reason": None}]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        usage = {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 2}}
        self.wfile.write(f"data: {json.dumps(usage)}\n\ndata: [DONE]\n\n".encode())


@pytest.fixture
def gateway():
    _Gateway.calls = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Gateway)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/v1"
    srv.shutdown()


def _client(url: str, key: str = "sk-test") -> OllamaClient:
    return OllamaClient(url, "qwen3:30b-a3b", "nomic-embed-text", api_key=key, num_ctx=8192)


def test_host_ending_in_v1_selects_the_openai_api(gateway):
    assert _client(gateway).openai
    assert not OllamaClient("http://gpu:11434", "a", "b").openai


def test_models_version_embed_and_chat(gateway):
    c = _client(gateway)
    assert "nomic-embed-text" in c.models()
    assert "gateway" in c.version()
    vecs = c.embed(["a", "b", "c"])
    assert vecs == [[0.0, 1.0], [1.0, 1.0], [2.0, 1.0]]
    path, body = _Gateway.calls[-1]
    assert path == "/v1/embeddings" and body["input"][0].startswith("search_document: ")
    assert c.chat([{"role": "user", "content": "hi"}]) == "Lorekeeper"
    path, body = _Gateway.calls[-1]
    assert path == "/v1/chat/completions" and body["stream"] and body["num_ctx"] == 8192
    assert c.last_stats["eval_count"] == 2


def test_bad_key_is_a_clear_error(gateway):
    with pytest.raises(OllamaError, match="API key"):
        _client(gateway, key="wrong").embed(["x"])
