"""Retrieval modes for code search (Phase 1 experiments).

  A  keyword (BM25F, CodeSearchService) - the existing search
  B  vector: cosine similarity over local embeddings of code units
  C  A + B fused with reciprocal rank fusion (top 30 of each)
  D  C, then the top 30 reranked by Qwen3-Reranker
  E  D, after adding the graph neighbours (callers, callees, container,
     imports) of the top 5 fused results
  auto  rule-based router: "what calls X" ->
        the call graph (Impact Analysis); everything else -> C

Every mode returns the same result shape as CodeSearchService.search.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

RRF_K = 60
FUSE_DEPTH = 30
RERANK_DEPTH = int(__import__('os').environ.get('REPOMIND_RERANK_DEPTH', 20))
EXPAND_FROM = 5
EXPAND_MAX = 20
# Routes chosen from the Phase 1 experiments (benchmarks/README.md): the reranker
# (D) and graph expansion (E) were not better enough to pay their 1.4-2.3 s per
# query on a 16 GB laptop, so conceptual and cross-file questions use C.
CONCEPTUAL_MODE = "C"
CROSS_FILE_MODE = "C"
EXACT_MODE = "C"         # A ranks the definition first less often (MRR 90 vs 96)
MODES = ("A", "B", "C", "D", "E", "auto")

_IDENT = r"[A-Za-z_$][\w$]*"
_EXACT_RE = re.compile(rf"`[^`]+`|\b{_IDENT}\(\)|\b{_IDENT}\.{_IDENT}\b|\b[a-z]+[A-Z]\w*\b|\b\w+_\w+\b")
_DEFINED_RE = re.compile(r"\b(where|which file)\b.*\b(defined|declared|implemented)\b", re.I)
_DEPENDENCY_RE = re.compile(r"\b(what|who|which)\b.*\b(calls?|uses?|invokes?|depends on|imports?)\b|\bcallers? of\b|\bwhat breaks\b", re.I)
_FLOW_RE = re.compile(r"\bhow (does|do|is|are)\b|\bflow\b|\bfrom .+ to\b|\bend[- ]to[- ]end\b|\blifecycle\b|\bbetween\b", re.I)


def classify(query: str) -> str:
    """exact | dependency | cross_file | conceptual (heuristic, no model call)."""
    q = query.strip()
    if _DEPENDENCY_RE.search(q) and _EXACT_RE.search(q):
        return "dependency"
    if _DEFINED_RE.search(q) or (len(q.split()) <= 3 and _EXACT_RE.search(q)):
        return "exact"
    if _FLOW_RE.search(q):
        return "cross_file"
    return "conceptual"


def _symbol(query: str) -> Optional[str]:
    m = re.search(r"`([^`]+)`", query)
    if m:
        return m.group(1).strip().rstrip("()")
    for tok in re.findall(rf"{_IDENT}(?:\.{_IDENT})*\(?\)?", query):
        t = tok.rstrip("()")
        if "_" in t or "." in t or re.search(r"[a-z][A-Z]", t) or tok.endswith("()"):
            return t
    return None


class HybridRetriever:
    def __init__(self, client):
        from app.services.code_search_service import CodeSearchService
        self._client = client
        self._kw = CodeSearchService(client)

    # ── building blocks ─────────────────────────────────────────────────

    def _docs(self, analysis_id: str) -> Dict[str, Any]:
        idx = self._kw._index(analysis_id)
        by_id = getattr(idx, "_by_id", None)
        if by_id is None:
            by_id = {d.id: d for d in idx.docs}
            idx._by_id = by_id
        return by_id

    def _keyword(self, analysis_id, query, k):
        return self._kw.search(analysis_id, query, top_k=k)["results"]

    def _vector(self, analysis_id, query, k, model):
        from app.services import embedding_service
        from app.services.code_search_service import CATEGORY_FACTOR
        docs = self._docs(analysis_id)
        scored = []
        # Over-fetch, then apply the same source > docs > tests preference as the keyword ranker
        for nid, sim in embedding_service.vector_search(self._client, analysis_id, query, k=k * 2, model=model):
            d = docs.get(nid)
            if d is not None:
                scored.append((sim * CATEGORY_FACTOR.get(d.category, 0.7), sim, d))
        scored.sort(key=lambda x: -x[0])
        return [self._kw._result(d, sim, {}, [], {}) | {"reason": f"similar meaning (cosine {sim:.2f})"}
                for _, sim, d in scored[:k]]

    @staticmethod
    def _rrf(*lists: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        score: Dict[str, float] = {}
        first: Dict[str, Dict[str, Any]] = {}
        for lst in lists:
            for rank, r in enumerate(lst):
                score[r["id"]] = score.get(r["id"], 0.0) + 1.0 / (RRF_K + rank + 1)
                first.setdefault(r["id"], r)
        ranked = sorted(score, key=lambda i: -score[i])
        top = score[ranked[0]] if ranked else 1.0
        return [dict(first[i], score=round(score[i] / top, 3)) for i in ranked]

    def _text(self, analysis_id: str, r: Dict[str, Any]) -> str:
        from app.services.source_cache import default_cache
        snap = self._snapshot(analysis_id)
        code = None
        if snap and r.get("filePath"):
            start = r.get("lineStart") or 1
            end = r.get("lineEnd") or start + (60 if r.get("type") == "file" else 30)
            code = default_cache().read_file(snap, r["filePath"], start, min(end, start + 80))
        parts = [f"{r.get('filePath')}  {r.get('type')} {r.get('name')}", r.get("snippet") or "", code or ""]
        return "\n".join(p for p in parts if p)[:2000]

    _snapshots: Dict[str, Optional[str]] = {}

    def _snapshot(self, analysis_id: str) -> Optional[str]:
        if analysis_id not in self._snapshots:
            rows = self._client.run_query("MATCH (r:Repository {id: $r}) RETURN r.source_snapshot AS s",
                                          {"r": f"repo:{analysis_id}"})
            self._snapshots[analysis_id] = rows[0]["s"] if rows else None
        return self._snapshots[analysis_id]

    def _rerank(self, analysis_id, query, results, depth=None):
        from app.services import reranker_service
        depth = depth or RERANK_DEPTH
        cand = results[:depth]
        scores = reranker_service.score(query, [self._text(analysis_id, r) for r in cand])
        ranked = sorted(zip(cand, scores), key=lambda x: -x[1])
        return [dict(r, score=round(s, 3), reason=f"{r.get('reason', '')}; reranker {s:.2f}".lstrip("; "))
                for r, s in ranked] + results[depth:]

    def _expand(self, analysis_id, seeds):
        """Graph neighbours of the seed results, with a lower prior score."""
        ids = [r["id"] for r in seeds[:EXPAND_FROM]]
        rows = self._client.run_query(
            """
            UNWIND $ids AS sid
            MATCH (s {id: sid}) WHERE s:Function OR s:Class OR s:File
            OPTIONAL MATCH (s)-[:FUNCTION_CALLS_FUNCTION|FILE_CALLS_FUNCTION]-(c)
            OPTIONAL MATCH (f:File)-[:FILE_CONTAINS_FUNCTION|FILE_CONTAINS_CLASS]->(s)
            OPTIONAL MATCH (s)-[:FILE_IMPORTS_FILE]-(g:File)
            WITH collect(DISTINCT c.id) + collect(DISTINCT f.id) + collect(DISTINCT g.id) AS n
            UNWIND n AS nid
            RETURN DISTINCT nid
            """,
            {"ids": ids},
        )
        docs = self._docs(analysis_id)
        have = {r["id"] for r in seeds}
        out = []
        for r in rows:
            d = docs.get(r["nid"])
            if d is not None and d.id not in have:
                out.append(self._kw._result(d, 0.0, {}, [], {}) | {"reason": "graph neighbour of a top result"})
            if len(out) >= EXPAND_MAX:
                break
        return out

    def _dependency(self, analysis_id, query, k):
        """'What calls X': callers from the call graph, grouped by file."""
        from app.services.impact_service import ImpactService
        sym = _symbol(query)
        if not sym:
            return None
        res = ImpactService(self._client).analyze(analysis_id, sym)
        if not res or not res["callers"]:
            return None
        docs = self._docs(analysis_id)
        out, seen = [], set()
        for c in res["callers"]:
            d = docs.get(c["id"])
            if d is None or c["id"] in seen:
                continue
            seen.add(c["id"])
            out.append(self._kw._result(d, 1.0 / c["hop"], {}, [], {}) | {"reason": f"calls `{sym}` ({'directly' if c['hop'] == 1 else str(c['hop']) + ' hops away'})"})
            if len(out) >= k:
                break
        return out

    # ── modes ───────────────────────────────────────────────────────────

    def search(self, analysis_id: str, query: str, top_k: int = 10, mode: str = "A",
               model: Optional[str] = None) -> Dict[str, Any]:
        from app.services import embedding_service
        t0 = time.time()
        route = mode
        has_vectors = mode != "A" and embedding_service.has_index(self._client, analysis_id, model)
        if mode == "auto":
            cat = classify(query)
            route = {"exact": EXACT_MODE, "cross_file": CROSS_FILE_MODE, "conceptual": CONCEPTUAL_MODE}.get(cat, "dependency")
            if route == "dependency":
                deps = self._dependency(analysis_id, query, top_k)
                if deps:
                    return self._wrap(analysis_id, query, deps, t0, "auto:dependency")
                route = CROSS_FILE_MODE
            route_label = f"auto:{cat}->{route}"
        else:
            route_label = mode
        if route != "A" and not has_vectors:
            route, route_label = "A", route_label + " (no semantic index yet: keyword)"
        if route == "A":
            results = self._keyword(analysis_id, query, top_k)
        elif route == "B":
            results = self._vector(analysis_id, query, top_k, model)
        else:
            fused = self._rrf(self._keyword(analysis_id, query, FUSE_DEPTH), self._vector(analysis_id, query, FUSE_DEPTH, model))
            if route == "E":
                # Same reranking budget as D: half fused results, half their graph neighbours
                half = RERANK_DEPTH // 2
                cand = fused[:half] + self._expand(analysis_id, fused)[:half]
                results = self._rerank(analysis_id, query, cand, depth=len(cand)) + fused[half:]
            elif route == "D":
                results = self._rerank(analysis_id, query, fused)
            else:
                results = fused
        return self._wrap(analysis_id, query, results[:top_k], t0, route_label)

    def _wrap(self, analysis_id, query, results, t0, route):
        from app.services.code_search_service import _synthesis
        return {"query": query, "analysis_id": analysis_id, "results": results, "synthesis": _synthesis(query, results),
                "latency_ms": int((time.time() - t0) * 1000), "route": route,
                "indexed": len(self._docs(analysis_id)), "error": None}
