"""Local embeddings for code search.

Each function, class and file of an analysis becomes one *code unit*: its
path, qualified name, signature, doc comment and code (read from the
commit-pinned source cache). Units are embedded with a local model and stored
on ``CodeUnit`` nodes in Neo4j (one per unit and model, linked to the symbol).

Search keeps an in-memory matrix per (analysis, model) and computes exact
cosine similarity: Neo4j 5.26's vector index cannot filter by analysis, and a
repository has at most tens of thousands of units, so a dot product is both
exact and fast. Embeddings are cached by (model, SHA-256 of the text) in
SQLite, so re-analysing a repository only embeds what changed.

Models load lazily on first use and are released after REPOMIND_MODEL_IDLE_S
seconds without use. Nothing here calls a remote API.
"""
from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

MODELS: Dict[str, Dict[str, Any]] = {
    # key: {hf id, query instruction, kwargs}
    "qwen3-0.6b": {"id": "Qwen/Qwen3-Embedding-0.6B", "query_prompt_name": "query", "kwargs": {}},
    # Needs transformers < 5 (its remote code imports a removed helper); bake-off only.
    "jina-code-v2": {"id": "jinaai/jina-embeddings-v2-base-code", "query_prompt_name": None,
                     "kwargs": {"trust_remote_code": True,
                                "revision": os.environ.get("REPOMIND_JINA_REVISION") or None}},
}
MAX_CHARS = 2000          # ~512 tokens of code per unit
BATCH = 32
_INDEX_CACHE_SIZE = 6


def default_model() -> str:
    return os.environ.get("REPOMIND_EMBEDDING_MODEL", "qwen3-0.6b")


# ── model loading ────────────────────────────────────────────────────────────

_models: Dict[str, Any] = {}
_last_used: Dict[str, float] = {}
_model_lock = threading.Lock()


def _device() -> str:
    import torch
    if torch.backends.mps.is_available():
        return "mps"
    return "cuda" if torch.cuda.is_available() else "cpu"


def get_model(key: str):
    with _model_lock:
        m = _models.get(key)
        if m is None:
            from sentence_transformers import SentenceTransformer
            spec = MODELS[key]
            kwargs = {k: v for k, v in spec["kwargs"].items() if v is not None}
            t = time.time()
            m = SentenceTransformer(spec["id"], device=_device(), **kwargs)
            m.max_seq_length = min(m.max_seq_length or 512, 512)
            _models[key] = m
            logger.info("[embeddings] loaded %s on %s in %.1fs", spec["id"], _device(), time.time() - t)
            _start_idle_reaper()
        _last_used[key] = time.time()
        return m


def release_idle_models(idle_s: Optional[float] = None) -> None:
    idle_s = float(os.environ.get("REPOMIND_MODEL_IDLE_S", 600)) if idle_s is None else idle_s
    with _model_lock:
        for key in list(_models):
            if time.time() - _last_used.get(key, 0) > idle_s:
                del _models[key]
                logger.info("[embeddings] released %s", key)
    try:
        import gc, torch
        gc.collect()
        if torch.backends.mps.is_available():
            torch.mps.empty_cache()
    except Exception:
        pass


_reaper_started = False


def _start_idle_reaper() -> None:
    """Release models (embedder and reranker) after REPOMIND_MODEL_IDLE_S idle seconds."""
    global _reaper_started
    if _reaper_started:
        return
    _reaper_started = True

    def loop():
        while True:
            time.sleep(60)
            try:
                release_idle_models()
                from app.services import reranker_service
                idle = float(os.environ.get("REPOMIND_MODEL_IDLE_S", 600))
                if reranker_service._state and time.time() - reranker_service._state.get("last_used", 0) > idle:
                    reranker_service.release()
            except Exception as exc:  # never let the reaper die
                logger.debug("model reaper: %s", exc)
    threading.Thread(target=loop, name="model-idle-reaper", daemon=True).start()


def encode(key: str, texts: List[str], is_query: bool = False):
    import numpy as np
    model = get_model(key)
    prompt = MODELS[key]["query_prompt_name"] if is_query else None
    kw = {"prompt_name": prompt} if prompt else {}
    vecs = model.encode(texts, batch_size=BATCH, normalize_embeddings=True, convert_to_numpy=True,
                        show_progress_bar=False, **kw)
    return np.asarray(vecs, dtype="float32")


# ── persistent embedding cache ──────────────────────────────────────────────

class EmbeddingCache:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS emb (model TEXT, h TEXT, vec BLOB, PRIMARY KEY (model, h))")

    def _conn(self):
        return sqlite3.connect(self.path, timeout=30)

    def get_many(self, model: str, hashes: List[str]) -> Dict[str, bytes]:
        out: Dict[str, bytes] = {}
        with self._conn() as c:
            for i in range(0, len(hashes), 500):
                chunk = hashes[i:i + 500]
                q = f"SELECT h, vec FROM emb WHERE model = ? AND h IN ({','.join('?' * len(chunk))})"
                out.update({h: v for h, v in c.execute(q, [model, *chunk])})
        return out

    def put_many(self, model: str, items: List[Tuple[str, bytes]]) -> None:
        with self._conn() as c:
            c.executemany("INSERT OR REPLACE INTO emb VALUES (?, ?, ?)", [(model, h, v) for h, v in items])


def _cache() -> EmbeddingCache:
    from app.core.config import settings
    return EmbeddingCache(str(settings.storage_dir / "embedding_cache" / "embeddings.sqlite"))


# ── code units ───────────────────────────────────────────────────────────────

def load_units(client, analysis_id: str) -> List[Dict[str, Any]]:
    """Functions, classes and current files of an analysis, with the text to embed."""
    from app.services.source_cache import default_cache
    snap = (client.run_query("MATCH (r:Repository {id: $r}) RETURN r.source_snapshot AS s",
                             {"r": f"repo:{analysis_id}"}) or [{}])[0].get("s")
    cache = default_cache()
    rows = client.run_query(
        """
        MATCH (f:File {analysis_id: $a})-[:FILE_CONTAINS_FUNCTION]->(n:Function)
        WHERE coalesce(f.exists_in_current_snapshot, true)
        RETURN n.id AS id, 'function' AS type, n.name AS name, f.rel_path AS path, n.line_number AS line,
               n.end_line AS end, coalesce(n.params_str, '') AS params, coalesce(n.docstring, '') AS doc,
               coalesce(n.body_snippet, '') AS body, coalesce(f.category, 'source') AS category
        UNION ALL
        MATCH (f:File {analysis_id: $a})-[:FILE_CONTAINS_CLASS]->(n:Class)
        WHERE coalesce(f.exists_in_current_snapshot, true)
        RETURN n.id AS id, 'class' AS type, n.name AS name, f.rel_path AS path, n.line_number AS line,
               null AS end, '' AS params, coalesce(n.docstring, '') AS doc, coalesce(n.methods_str, '') AS body,
               coalesce(f.category, 'source') AS category
        UNION ALL
        MATCH (f:File {analysis_id: $a}) WHERE coalesce(f.exists_in_current_snapshot, true)
        RETURN f.id AS id, 'file' AS type, f.rel_path AS name, f.rel_path AS path, 1 AS line, null AS end,
               '' AS params, '' AS doc, '' AS body, coalesce(f.category, 'source') AS category
        """,
        {"a": analysis_id},
    )
    units = []
    for r in rows:
        qual = r["id"].split(":", 3)[-1].split("#")[0] if r["type"] != "file" else r["path"]
        code = None
        if snap and r["path"]:
            if r["type"] == "function" and r["line"]:
                code = cache.read_file(snap, r["path"], r["line"], (r["end"] or r["line"] + 40))
            elif r["type"] == "class" and r["line"]:
                code = cache.read_file(snap, r["path"], r["line"], r["line"] + 30)
            elif r["type"] == "file":
                code = cache.read_file(snap, r["path"], 1, 60)
        if code is None:
            code = r["body"] or ""
        header = f"{r['path']}\n{r['type']} {qual}" + (f"({r['params']})" if r["params"] else "")
        text = "\n".join(p for p in (header, r["doc"], code) if p)[:MAX_CHARS]
        units.append({**r, "qualname": qual, "text": text,
                      "hash": hashlib.sha256(text.encode("utf-8")).hexdigest()})
    return units


# ── indexing ─────────────────────────────────────────────────────────────────

_status: Dict[Tuple[str, str], Dict[str, Any]] = {}


def index_status(analysis_id: str, model: str, client=None) -> Dict[str, Any]:
    st = _status.get((analysis_id, model))
    if st:
        return st
    if client is not None:  # after a restart: an index exists if its code units do
        rows = client.run_query("MATCH (c:CodeUnit {analysis_id: $a, model: $m}) RETURN count(c) AS n",
                                {"a": analysis_id, "m": model})
        if rows and rows[0]["n"]:
            return {"state": "ready", "units": rows[0]["n"]}
    return {"state": "none"}


def index_analysis(client, analysis_id: str, model: Optional[str] = None) -> Dict[str, Any]:
    """Embed every code unit of an analysis and store CodeUnit nodes. Returns timings."""
    import numpy as np
    model = model or default_model()
    st = _status[(analysis_id, model)] = {"state": "building", "done": 0, "total": 0, "started": time.time()}
    t0 = time.time()
    units = load_units(client, analysis_id)
    st["total"] = len(units)
    t_load = time.time() - t0
    cache = _cache()
    cached = cache.get_many(model, [u["hash"] for u in units])
    todo = [u for u in units if u["hash"] not in cached]
    t1 = time.time()
    new: List[Tuple[str, bytes]] = []
    for i in range(0, len(todo), 256):
        chunk = todo[i:i + 256]
        vecs = encode(model, [u["text"] for u in chunk])
        new += [(u["hash"], v.astype("float16").tobytes()) for u, v in zip(chunk, vecs)]
        st["done"] = len(units) - len(todo) + i + len(chunk)
    cache.put_many(model, new)
    t_embed = time.time() - t1
    vec_of = {**cached, **dict(new)}
    t2 = time.time()
    batch = [{"id": f"cu:{model}:{u['id']}", "node": u["id"], "analysis_id": analysis_id, "model": model,
              "hash": u["hash"], "embedding": np.frombuffer(vec_of[u["hash"]], dtype="float16").astype("float32").tolist()}
             for u in units]
    for i in range(0, len(batch), 1000):
        client.run_write_query(
            """
            UNWIND $batch AS u
            MERGE (c:CodeUnit {id: u.id})
            SET c.analysis_id = u.analysis_id, c.model = u.model, c.node_id = u.node, c.text_hash = u.hash,
                c.embedding = u.embedding
            WITH c, u
            CALL { WITH u MATCH (n:Function {id: u.node}) RETURN n
                   UNION WITH u MATCH (n:Class {id: u.node}) RETURN n
                   UNION WITH u MATCH (n:File {id: u.node}) RETURN n }
            MERGE (c)-[:EMBEDS]->(n)
            """,
            {"batch": batch[i:i + 1000]},
        )
    t_store = time.time() - t2
    forget_analysis(analysis_id)
    result = {"state": "ready", "units": len(units), "embedded": len(todo), "reused": len(units) - len(todo),
              "seconds": {"load_units": round(t_load, 1), "embed": round(t_embed, 1), "store": round(t_store, 1),
                          "total": round(time.time() - t0, 1)}}
    _status[(analysis_id, model)] = {**result, "done": len(units), "total": len(units)}
    logger.info("[embeddings] %s %s: %s", analysis_id, model, result)
    return result


# ── query-time vector index ─────────────────────────────────────────────────

_vec_index: "OrderedDict[Tuple[str, str], Dict[str, Any]]" = OrderedDict()
_vec_lock = threading.Lock()


def forget_analysis(analysis_id: str) -> None:
    with _vec_lock:
        for k in [k for k in _vec_index if k[0] == analysis_id]:
            del _vec_index[k]


def _vector_index(client, analysis_id: str, model: str) -> Optional[Dict[str, Any]]:
    import numpy as np
    key = (analysis_id, model)
    with _vec_lock:
        if key in _vec_index:
            _vec_index.move_to_end(key)
            return _vec_index[key]
    rows = client.run_query(
        "MATCH (c:CodeUnit {analysis_id: $a, model: $m}) RETURN c.node_id AS id, c.embedding AS e",
        {"a": analysis_id, "m": model},
    )
    if not rows:
        return None
    idx = {"ids": [r["id"] for r in rows], "matrix": np.asarray([r["e"] for r in rows], dtype="float32")}
    with _vec_lock:
        _vec_index[key] = idx
        while len(_vec_index) > _INDEX_CACHE_SIZE:
            _vec_index.popitem(last=False)
    return idx


def has_index(client, analysis_id: str, model: Optional[str] = None) -> bool:
    return _vector_index(client, analysis_id, model or default_model()) is not None


def vector_search(client, analysis_id: str, query: str, k: int = 30, model: Optional[str] = None) -> List[Tuple[str, float]]:
    """(node_id, cosine similarity) for the k nearest code units, best first."""
    import numpy as np
    model = model or default_model()
    idx = _vector_index(client, analysis_id, model)
    if idx is None:
        return []
    q = encode(model, [query], is_query=True)[0]
    sims = idx["matrix"] @ q
    top = np.argsort(-sims)[:k]
    return [(idx["ids"][i], float(sims[i])) for i in top]
