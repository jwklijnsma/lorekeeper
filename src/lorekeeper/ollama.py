"""Minimal Ollama client: embeddings and streamed chat.

`timeout` is the maximum silence between two streamed chunks, so a slow but working
generation is never cut off. Embeddings use /api/embed (Ollama >= 0.3) and fall back to
the older one-at-a-time /api/embeddings.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator

import requests


class OllamaError(RuntimeError):
    pass


# Some embedding models are trained with a task prefix; using it noticeably improves
# retrieval. (document prefix, query prefix)
EMBED_PREFIXES = {
    "nomic-embed": ("search_document: ", "search_query: "),
    "mxbai-embed": ("", "Represent this sentence for searching relevant passages: "),
    "snowflake-arctic-embed": ("", "Represent this sentence for searching relevant passages: "),
    "e5": ("passage: ", "query: "),
}


def embed_prefixes(model: str) -> tuple[str, str]:
    name = model.lower()
    for key, pair in EMBED_PREFIXES.items():
        if key in name:
            return pair
    return ("", "")


class OllamaClient:
    def __init__(self, host: str, chat_model: str, embed_model: str, *, api_key: str = "",
                 timeout: int = 600, temperature: float = 0.2, num_ctx: int = 16384,
                 keep_alive: str = "30m"):
        self.host = host.rstrip("/")
        self.chat_model = chat_model
        self.embed_model = embed_model
        self.timeout = timeout
        self.temperature = temperature
        self.num_ctx = num_ctx
        self.keep_alive = keep_alive
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "lorekeeper"
        if api_key:
            self.session.headers["Authorization"] = f"Bearer {api_key}"
        self._legacy_embed = False
        self.doc_prefix, self.query_prefix = embed_prefixes(embed_model)
        self.last_stats: dict = {}

    # -- health ----------------------------------------------------------------
    def version(self) -> str:
        r = self.session.get(f"{self.host}/api/version", timeout=15)
        r.raise_for_status()
        return r.json().get("version", "?")

    def models(self) -> list[str]:
        r = self.session.get(f"{self.host}/api/tags", timeout=15)
        r.raise_for_status()
        return [m.get("name", "") for m in r.json().get("models", [])]

    @staticmethod
    def has(names: list[str], model: str) -> bool:
        want = model if ":" in model else model + ":latest"
        return want in names or model in names

    # -- embeddings ------------------------------------------------------------
    def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        if not texts:
            return []
        prefix = self.query_prefix if query else self.doc_prefix
        texts = [prefix + t for t in texts]
        if not self._legacy_embed:
            r = self._post("/api/embed", {"model": self.embed_model, "input": texts,
                                          "keep_alive": self.keep_alive, "truncate": True})
            if r.status_code == 404 and "model" not in r.text.lower():
                self._legacy_embed = True
            else:
                self._check(r, self.embed_model)
                vecs = r.json().get("embeddings") or []
                if len(vecs) != len(texts):
                    raise OllamaError(f"asked for {len(texts)} embeddings, got {len(vecs)}")
                return vecs
        out = []
        for t in texts:
            r = self._post("/api/embeddings", {"model": self.embed_model, "prompt": t,
                                               "keep_alive": self.keep_alive})
            self._check(r, self.embed_model)
            out.append(r.json()["embedding"])
        return out

    # -- chat ------------------------------------------------------------------
    def chat_stream(self, messages: list[dict], *, model: str | None = None) -> Iterator[str]:
        model = model or self.chat_model
        payload = {
            "model": model, "stream": True, "keep_alive": self.keep_alive,
            "messages": messages,
            "options": {"temperature": self.temperature, "num_ctx": self.num_ctx},
        }
        try:
            with self.session.post(f"{self.host}/api/chat", json=payload, stream=True,
                                   timeout=(15, self.timeout)) as r:
                self._check(r, model)
                for line in r.iter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    if data.get("error"):
                        raise OllamaError(f"Ollama: {data['error']}")
                    piece = (data.get("message") or {}).get("content", "")
                    if piece:
                        yield piece
                    if data.get("done"):
                        self.last_stats = {k: data.get(k) for k in (
                            "prompt_eval_count", "eval_count", "eval_duration", "total_duration")}
                        break
        except requests.Timeout as exc:
            raise OllamaError(f"no output from {model} for {self.timeout}s") from exc
        except requests.ConnectionError as exc:
            raise OllamaError(f"cannot reach Ollama at {self.host}: {exc}") from exc

    def chat(self, messages: list[dict], **kw) -> str:
        return "".join(self.chat_stream(messages, **kw))

    # -- helpers ---------------------------------------------------------------
    def _post(self, path: str, payload: dict, attempts: int = 3) -> requests.Response:
        for i in range(attempts):
            try:
                return self.session.post(f"{self.host}{path}", json=payload, timeout=(15, self.timeout))
            except requests.ConnectionError as exc:
                if i == attempts - 1:
                    raise OllamaError(f"cannot reach Ollama at {self.host}: {exc}") from exc
                time.sleep(2 * (i + 1))
            except requests.Timeout as exc:
                raise OllamaError(f"Ollama did not answer {path} within {self.timeout}s") from exc
        raise AssertionError("unreachable")

    def _check(self, r: requests.Response, model: str) -> None:
        if r.status_code == 404:
            raise OllamaError(f"model '{model}' not found on {self.host} (run: ollama pull {model})")
        if r.status_code >= 400:
            try:
                msg = r.json().get("error", r.text)
            except ValueError:
                msg = r.text
            raise OllamaError(f"Ollama {r.status_code}: {msg[:300]}")
