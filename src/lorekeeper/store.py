"""The index: one SQLite file with documents, chunks, embeddings and a full-text index.

Search is hybrid: cosine similarity on the embeddings (numpy, all in memory) and BM25 on
SQLite FTS5, merged with reciprocal rank fusion. Exact terms (an error message, a CVE, a
module name like `ansible.builtin.lineinfile`) are found by FTS even when the embedding
model has never seen them; meaning ("how do I add a worker node") comes from the vectors.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS docs (
  id INTEGER PRIMARY KEY,
  source TEXT NOT NULL,
  path TEXT NOT NULL,
  title TEXT,
  kind TEXT,
  url TEXT,
  hash TEXT,
  size INTEGER,
  indexed_at REAL,
  UNIQUE (source, path)
);
CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY,
  doc_id INTEGER NOT NULL REFERENCES docs(id) ON DELETE CASCADE,
  ord INTEGER,
  heading TEXT,
  text TEXT,
  emb BLOB
);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  text, heading, title, tokenize = "porter unicode61 tokenchars '_'"
);
"""


@dataclass
class Hit:
    chunk_id: int
    doc_id: int
    source: str
    path: str
    title: str
    kind: str
    url: str
    heading: str
    text: str
    score: float
    vec_rank: int | None = None
    fts_rank: int | None = None

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


class Store:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._local = threading.local()
        self._lock = threading.Lock()
        self._matrix: np.ndarray | None = None
        self._ids: np.ndarray | None = None
        self._docs: np.ndarray | None = None
        self._gen = -1
        with self.db as db:
            db.executescript(SCHEMA)

    # -- connection per thread (the web server is threaded) ---------------------
    @property
    def db(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=60)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = c
        return c

    def close(self):
        c = getattr(self._local, "conn", None)
        if c is not None:
            c.close()
            self._local.conn = None

    # -- meta --------------------------------------------------------------------
    def get_meta(self, key: str, default: str = "") -> str:
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key: str, value: str):
        with self.db as db:
            db.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (key, value))

    def _bump(self, db: sqlite3.Connection):
        db.execute("INSERT INTO meta(key,value) VALUES('generation','1') ON CONFLICT(key) "
                   "DO UPDATE SET value=CAST(value AS INTEGER)+1")

    def check_embedder(self, model: str, dim: int) -> None:
        """Refuse to mix vectors from two embedding models in one index."""
        have_model, have_dim = self.get_meta("embed_model"), self.get_meta("embed_dim")
        if not have_model:
            self.set_meta("embed_model", model)
            self.set_meta("embed_dim", str(dim))
            return
        if have_model != model or int(have_dim or 0) != dim:
            raise RuntimeError(
                f"the index was built with {have_model} ({have_dim} dims), not {model} ({dim} dims). "
                "Rebuild it: lorekeeper index --rebuild")

    # -- documents -----------------------------------------------------------------
    def doc_hashes(self, source: str) -> dict[str, str]:
        return {r["path"]: r["hash"] for r in
                self.db.execute("SELECT path, hash FROM docs WHERE source=?", (source,))}

    def replace_doc(self, source: str, path: str, *, title: str, kind: str, url: str,
                    hash: str, size: int, chunks: list[tuple[str, str]], vectors: list[list[float]]):
        vecs = np.asarray(vectors, dtype=np.float32)
        if len(chunks) != len(vecs):
            raise ValueError("chunks and vectors differ in length")
        if len(vecs):
            norms = np.linalg.norm(vecs, axis=1, keepdims=True)
            vecs = vecs / np.where(norms == 0, 1, norms)
        with self._lock, self.db as db:
            self._delete_doc(db, source, path)
            cur = db.execute(
                "INSERT INTO docs(source,path,title,kind,url,hash,size,indexed_at) VALUES(?,?,?,?,?,?,?,?)",
                (source, path, title, kind, url, hash, size, time.time()))
            doc_id = cur.lastrowid
            for i, ((heading, text), v) in enumerate(zip(chunks, vecs)):
                c = db.execute("INSERT INTO chunks(doc_id,ord,heading,text,emb) VALUES(?,?,?,?,?)",
                               (doc_id, i, heading, text, v.astype(np.float16).tobytes()))
                db.execute("INSERT INTO chunks_fts(rowid,text,heading,title) VALUES(?,?,?,?)",
                           (c.lastrowid, text, heading, title))
            self._bump(db)
        return doc_id

    def _delete_doc(self, db, source: str, path: str):
        row = db.execute("SELECT id FROM docs WHERE source=? AND path=?", (source, path)).fetchone()
        if row:
            db.execute("DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE doc_id=?)", (row[0],))
            db.execute("DELETE FROM chunks WHERE doc_id=?", (row[0],))
            db.execute("DELETE FROM docs WHERE id=?", (row[0],))

    def delete_docs(self, source: str, paths: list[str]):
        if not paths:
            return
        with self._lock, self.db as db:
            for p in paths:
                self._delete_doc(db, source, p)
            self._bump(db)

    def forget_source(self, source: str) -> int:
        paths = [r[0] for r in self.db.execute("SELECT path FROM docs WHERE source=?", (source,))]
        self.delete_docs(source, paths)
        return len(paths)

    def reset(self):
        with self._lock, self.db as db:
            db.execute("DELETE FROM chunks_fts")
            db.execute("DELETE FROM chunks")
            db.execute("DELETE FROM docs")
            db.execute("DELETE FROM meta WHERE key IN ('embed_model','embed_dim')")
            self._bump(db)
        self.db.execute("VACUUM")

    # -- stats ---------------------------------------------------------------------
    def stats(self) -> dict:
        rows = self.db.execute(
            "SELECT d.source, COUNT(DISTINCT d.id) docs, COUNT(c.id) chunks, MAX(d.indexed_at) last "
            "FROM docs d LEFT JOIN chunks c ON c.doc_id=d.id GROUP BY d.source ORDER BY d.source").fetchall()
        kinds = self.db.execute("SELECT kind, COUNT(*) n FROM docs GROUP BY kind ORDER BY n DESC").fetchall()
        size = Path(self.path).stat().st_size if Path(self.path).exists() else 0
        return {
            "sources": [dict(r) for r in rows],
            "kinds": {r["kind"]: r["n"] for r in kinds},
            "docs": sum(r["docs"] for r in rows),
            "chunks": sum(r["chunks"] for r in rows),
            "embed_model": self.get_meta("embed_model"),
            "embed_dim": int(self.get_meta("embed_dim") or 0),
            "db_bytes": size,
        }

    def doc(self, doc_id: int) -> dict | None:
        d = self.db.execute("SELECT * FROM docs WHERE id=?", (doc_id,)).fetchone()
        if not d:
            return None
        chunks = self.db.execute("SELECT id, ord, heading, text FROM chunks WHERE doc_id=? ORDER BY ord",
                                 (doc_id,)).fetchall()
        return {**dict(d), "chunks": [dict(c) for c in chunks]}

    # -- search ----------------------------------------------------------------------
    def _load_matrix(self):
        gen = int(self.get_meta("generation", "0") or 0)
        if self._matrix is not None and gen == self._gen:
            return
        with self._lock:
            rows = self.db.execute("SELECT id, doc_id, emb FROM chunks ORDER BY id").fetchall()
            dim = int(self.get_meta("embed_dim") or 0)
            if not rows or not dim:
                self._matrix = np.zeros((0, max(dim, 1)), dtype=np.float16)
                self._ids = np.zeros(0, dtype=np.int64)
                self._docs = np.zeros(0, dtype=np.int64)
            else:
                buf = b"".join(r["emb"] for r in rows)
                self._matrix = np.frombuffer(buf, dtype=np.float16).reshape(len(rows), dim)
                self._ids = np.fromiter((r["id"] for r in rows), dtype=np.int64, count=len(rows))
                self._docs = np.fromiter((r["doc_id"] for r in rows), dtype=np.int64, count=len(rows))
            self._gen = gen

    def _allowed_docs(self, sources: list[str] | None, kinds: list[str] | None) -> set[int] | None:
        if not sources and not kinds:
            return None
        q, args = "SELECT id FROM docs WHERE 1=1", []
        if sources:
            q += f" AND source IN ({','.join('?' * len(sources))})"
            args += sources
        if kinds:
            q += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += kinds
        return {r[0] for r in self.db.execute(q, args)}

    def vector_search(self, qvec: list[float], n: int, allowed: set[int] | None) -> list[int]:
        self._load_matrix()
        if self._matrix is None or not len(self._matrix):
            return []
        q = np.asarray(qvec, dtype=np.float32)
        if q.shape[0] != self._matrix.shape[1]:
            raise RuntimeError(f"query embedding has {q.shape[0]} dims, the index {self._matrix.shape[1]}; "
                               "was the embed model changed? lorekeeper index --rebuild")
        q /= np.linalg.norm(q) or 1.0
        scores = np.empty(len(self._matrix), dtype=np.float32)
        step = 65536
        for i in range(0, len(self._matrix), step):
            scores[i:i + step] = self._matrix[i:i + step].astype(np.float32) @ q
        if allowed is not None:
            mask = np.isin(self._docs, np.fromiter(allowed, dtype=np.int64, count=len(allowed)))
            scores[~mask] = -np.inf
        n = min(n, len(scores))
        top = np.argpartition(-scores, n - 1)[:n]
        top = top[np.argsort(-scores[top])]
        return [int(self._ids[i]) for i in top if np.isfinite(scores[i])]

    @staticmethod
    def fts_query(text: str) -> str:
        words = re.findall(r"[\w][\w.\-/:]*[\w]|\w", text.lower())
        stop = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are", "how",
                "do", "i", "my", "what", "with", "can", "be", "it", "this", "that", "de", "het",
                "een", "en", "van", "ik", "hoe", "wat", "op", "met", "voor"}
        terms = []
        for w in words:
            if w in stop or len(w) < 2:
                continue
            terms.append('"' + w.replace('"', "") + '"')
        return " OR ".join(dict.fromkeys(terms))[:2000]

    def fts_search(self, text: str, n: int, allowed: set[int] | None) -> list[int]:
        q = self.fts_query(text)
        if not q:
            return []
        try:
            rows = self.db.execute(
                "SELECT f.rowid, c.doc_id FROM chunks_fts f JOIN chunks c ON c.id=f.rowid "
                "WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts, 1.0, 2.0, 2.0) LIMIT ?",
                (q, n * 4 if allowed is not None else n)).fetchall()
        except sqlite3.OperationalError:
            return []
        out = [r[0] for r in rows if allowed is None or r[1] in allowed]
        return out[:n]

    def hits(self, ids: list[int]) -> dict[int, Hit]:
        if not ids:
            return {}
        rows = self.db.execute(
            f"SELECT c.id, c.doc_id, c.heading, c.text, d.source, d.path, d.title, d.kind, d.url "
            f"FROM chunks c JOIN docs d ON d.id=c.doc_id WHERE c.id IN ({','.join('?' * len(ids))})",
            ids).fetchall()
        return {r["id"]: Hit(r["id"], r["doc_id"], r["source"], r["path"], r["title"] or "", r["kind"] or "",
                             r["url"] or "", r["heading"] or "", r["text"], 0.0) for r in rows}

    def search(self, query: str, qvec: list[float] | None, *, k: int = 8, candidates: int = 50,
               max_per_doc: int = 3, sources: list[str] | None = None,
               kinds: list[str] | None = None) -> list[Hit]:
        allowed = self._allowed_docs(sources, kinds)
        if allowed is not None and not allowed:
            return []
        vec_ids = self.vector_search(qvec, candidates, allowed) if qvec is not None else []
        fts_ids = self.fts_search(query, candidates, allowed)
        rrf: dict[int, float] = {}
        K = 60
        for rank, cid in enumerate(vec_ids):
            rrf[cid] = rrf.get(cid, 0) + 1 / (K + rank)
        for rank, cid in enumerate(fts_ids):
            rrf[cid] = rrf.get(cid, 0) + 1 / (K + rank)
        ordered = sorted(rrf, key=lambda c: -rrf[c])
        hits = self.hits(ordered[: candidates * 2])
        vpos = {c: i for i, c in enumerate(vec_ids)}
        fpos = {c: i for i, c in enumerate(fts_ids)}
        per_doc: dict[int, int] = {}
        out: list[Hit] = []
        for cid in ordered:
            h = hits.get(cid)
            if not h:
                continue
            if per_doc.get(h.doc_id, 0) >= max_per_doc:
                continue
            per_doc[h.doc_id] = per_doc.get(h.doc_id, 0) + 1
            h.score = round(rrf[cid] * 1000, 2)
            h.vec_rank, h.fts_rank = vpos.get(cid), fpos.get(cid)
            out.append(h)
            if len(out) >= k:
                break
        return out
