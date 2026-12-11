"""Code search: BM25F ranking over a repository's functions, classes and files.

Each definition is indexed by four fields, weighted by how strongly a match in
that field says "this is the code you asked about":

    name  - the identifier split into words (subscribeWithSelector → subscribe,
            with, selector), plus the enclosing class            weight 4.0
    path  - folders and file name, split into words               weight 2.0
    doc   - docstring / JSDoc / Javadoc                           weight 1.5
    body  - the first lines of the code                           weight 0.6

Queries are tokenised the same way, with stop words removed, a light stemmer
and a small list of general programming synonyms (weight 0.5). Test files and
examples rank below source code; overloads of one method are merged.

Everything is computed from the analysed code; there is no model call.
"""
from __future__ import annotations

import math
import re
import threading
import time
from collections import OrderedDict, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple

FIELD_WEIGHTS = {"name": 4.0, "path": 2.0, "doc": 1.5, "body": 0.6}
K1, B = 1.2, 0.75
SYNONYM_WEIGHT = 0.5
CATEGORY_FACTOR = {"source": 1.0, "test": 0.4, "docs": 0.5}
TYPE_FACTOR = {"function": 1.0, "class": 1.05, "file": 0.85}
_CACHE_SIZE = 6

_STOP = frozenset("""
a an and are as at be by can could do does for from get gets how i if in into is it its me my of on or our
should so that the their them then there these this to use used uses using was we what when where which who
why will with you your code function method class file way""".split())

# General programming vocabulary: a query word also finds code using a synonym.
_SYNONYM_GROUPS = [
    "create new make build construct init instantiate generate",
    "convert transform",
    "delete remove destroy clear drop unset",
    "fetch retrieve read load lookup",
    "save store persist write",
    "update modify change patch",
    "error exception fail failure",
    "config configuration settings setting options option",
    "start run launch listen serve boot",
    "parse decode deserialize deserialization unmarshal",
    "serialize serialization encode stringify marshal dump",
    "check validate verify",
    "send respond reply emit",
    "request req",
    "response res resp",
    "auth authenticate authentication login",
    "database db",
    "route routes routing endpoint url",
    "template view render",
    "environment env",
    "sign signature signed hmac",
    "listener subscribe subscriber callback handler hook",
    "compare equal equality equals",
    "date time timestamp",
    "header headers",
    "redirect redirection",
    "cookie cookies",
    "number numeric",
    "property field attribute",
    "argument arg param parameter",
    "print printing indent formatting",
    "escape escaping",
    "rename name naming",
]
_SYNONYMS: Dict[str, List[str]] = defaultdict(list)
for _group in _SYNONYM_GROUPS:
    _words = _group.split()
    for _w in _words:
        _SYNONYMS[_w].extend(x for x in _words if x != _w)

_IDENT_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
_KEYWORDS = frozenset("""
return self this const let var def function if else elif for while try except catch finally raise throw
import from export default new null none true false public private protected static final void int
boolean string async await yield lambda pass break continue switch case typeof instanceof super""".split())


def stem(w: str) -> str:
    """Light suffix stripping, applied identically to queries and code."""
    if len(w) <= 3:
        return w
    for suf, rep in (("ies", "i"), ("sses", "ss"), ("ization", "ize"), ("ations", "ate"), ("ation", "ate"),
                     ("ables", ""), ("able", ""), ("ings", ""), ("ing", ""), ("ers", ""), ("er", ""),
                     ("ed", ""), ("es", ""), ("s", "")):
        if w.endswith(suf) and len(w) - len(suf) >= 3 and not (suf == "s" and w.endswith("ss")):
            w = w[: -len(suf)] + rep
            break
    if len(w) > 4 and w.endswith("e"):            # write/writer → writ, parse/parser → pars
        w = w[:-1]
    if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "ls":  # running → runn → run
        w = w[:-1]
    if len(w) > 3 and w.endswith("y"):                         # query/queries → queri
        w = w[:-1] + "i"
    return w


def split_identifier(text: str) -> List[str]:
    out: List[str] = []
    for ident in _IDENT_RE.findall(text or ""):
        parts = _CAMEL_RE.findall(ident) if not ident.islower() else [ident]
        out.extend(p.lower() for p in parts if p)
    return out


def tokens(text: str, drop_keywords: bool = False) -> List[str]:
    toks = []
    for t in split_identifier(text):
        if t in _STOP or (drop_keywords and t in _KEYWORDS) or len(t) < 2:
            continue
        toks.append(stem(t))
    return toks


class _Doc:
    __slots__ = ("id", "type", "name", "qualname", "file", "line", "end", "category", "doc", "body", "fields", "length", "name_words", "usage")

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


class _Index:
    def __init__(self, docs: List[_Doc]):
        self.docs = docs
        self.postings: Dict[str, List[Tuple[int, float]]] = defaultdict(list)
        lengths = []
        for i, d in enumerate(docs):
            tf: Dict[str, float] = defaultdict(float)
            length = 0.0
            for field, toks in d.fields.items():
                w = FIELD_WEIGHTS[field]
                for t in toks:
                    tf[t] += w
                length += w * len(toks)
            d.length = length or 1.0
            lengths.append(d.length)
            for t, v in tf.items():
                self.postings[t].append((i, v))
        self.avg_len = (sum(lengths) / len(lengths)) if lengths else 1.0
        n = len(docs) or 1
        self.idf = {t: math.log(1 + (n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self.postings.items()}

    def score(self, weighted_terms: Dict[str, float]) -> Dict[int, float]:
        scores: Dict[int, float] = defaultdict(float)
        for t, qw in weighted_terms.items():
            idf = self.idf.get(t)
            if not idf:
                continue
            for i, tf in self.postings[t]:
                d = self.docs[i]
                norm = tf * (K1 + 1) / (tf + K1 * (1 - B + B * d.length / self.avg_len))
                scores[i] += qw * idf * norm
        return scores


class CodeSearchService:
    _cache: "OrderedDict[str, _Index]" = OrderedDict()
    _lock = threading.Lock()

    def __init__(self, client):
        self._client = client

    # ── index ────────────────────────────────────────────────────────────

    def _load_docs(self, analysis_id: str) -> List[_Doc]:
        rows = self._client.run_query(
            """
            MATCH (f:File {analysis_id: $aid})-[:FILE_CONTAINS_FUNCTION]->(n:Function)
            WHERE coalesce(f.exists_in_current_snapshot, true)
            RETURN n.id AS id, 'function' AS type, n.name AS name, f.rel_path AS file, n.line_number AS line,
                   n.end_line AS end, coalesce(f.category, 'source') AS category,
                   coalesce(n.docstring, '') AS doc, coalesce(n.body_snippet, '') AS body
            UNION ALL
            MATCH (f:File {analysis_id: $aid})-[:FILE_CONTAINS_CLASS]->(n:Class)
            WHERE coalesce(f.exists_in_current_snapshot, true)
            RETURN n.id AS id, 'class' AS type, n.name AS name, f.rel_path AS file, n.line_number AS line,
                   n.end_line AS end, coalesce(f.category, 'source') AS category,
                   coalesce(n.docstring, '') AS doc, coalesce(n.methods_str, '') AS body
            UNION ALL
            MATCH (f:File {analysis_id: $aid})
            WHERE coalesce(f.exists_in_current_snapshot, true)
            RETURN f.id AS id, 'file' AS type, f.rel_path AS name, f.rel_path AS file, null AS line,
                   null AS end, coalesce(f.category, 'source') AS category, '' AS doc, '' AS body
            """,
            {"aid": analysis_id},
        )
        usage = self._usage_counts(analysis_id)
        docs: List[_Doc] = []
        for r in rows:
            node_id = r["id"] or ""
            file = r["file"] or ""
            if r["type"] == "file":
                qual = file
                name_text = file.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            else:
                tail = node_id.split(":", 3)[-1] if node_id.count(":") >= 3 else (r["name"] or "")
                qual = tail.split("#")[0] or (r["name"] or "")
                name_text = qual.replace(".", " ")
            name_words = split_identifier(r["name"] if r["type"] != "file" else name_text)
            path_text = file.rsplit(".", 1)[0].replace("/", " ")
            docs.append(_Doc(
                id=node_id, type=r["type"], name=r["name"] or qual, qualname=qual, file=file,
                line=r["line"], end=r["end"], category=r["category"] or "source",
                doc=r["doc"] or "", body=r["body"] or "",
                name_words=[stem(w) for w in name_words],
                usage=usage.get(node_id, 0) + usage.get(f"file:{file}", 0),
                fields={
                    "name": tokens(name_text),
                    "path": tokens(path_text),
                    "doc": tokens(r["doc"] or ""),
                    "body": tokens(r["body"] or "", drop_keywords=True)[:80],
                },
            ))
        return docs

    def _usage_counts(self, analysis_id: str) -> Dict[str, int]:
        """Callers per function/class and importing files per file."""
        out: Dict[str, int] = {}
        for r in self._client.run_query(
            """
            MATCH (n:Function {analysis_id: $aid})<-[r:FUNCTION_CALLS_FUNCTION|FILE_CALLS_FUNCTION]-()
            RETURN n.id AS id, count(r) AS n
            UNION ALL
            MATCH (n:Class {analysis_id: $aid})<-[r:FUNCTION_CALLS_FUNCTION|FILE_CALLS_FUNCTION]-()
            RETURN n.id AS id, count(r) AS n
            """, {"aid": analysis_id}):
            out[r["id"]] = r["n"]
        for r in self._client.run_query(
            """
            MATCH (f:File {analysis_id: $aid})<-[r:FILE_IMPORTS_FILE]-()
            RETURN f.rel_path AS path, count(r) AS n
            """, {"aid": analysis_id}):
            out[f"file:{r['path']}"] = r["n"]
        return out

    def _index(self, analysis_id: str) -> _Index:
        with self._lock:
            idx = self._cache.get(analysis_id)
            if idx is not None:
                self._cache.move_to_end(analysis_id)
                return idx
        idx = _Index(self._load_docs(analysis_id))  # analyses never change, so no invalidation
        with self._lock:
            self._cache[analysis_id] = idx
            while len(self._cache) > _CACHE_SIZE:
                self._cache.popitem(last=False)
        return idx

    # ── query ────────────────────────────────────────────────────────────

    @staticmethod
    def _query_terms(query: str) -> Tuple[Dict[str, float], List[str], Dict[str, str]]:
        words = [w for w in split_identifier(query) if w not in _STOP and len(w) >= 2]
        stems = [stem(w) for w in words]
        shown = {s: w for w, s in zip(words, stems)}   # stem → the word the user typed
        terms: Dict[str, float] = {}
        for w, s in zip(words, stems):
            terms[s] = max(terms.get(s, 0), 1.0)
            for syn in _SYNONYMS.get(w, []) + _SYNONYMS.get(s, []):
                ss = stem(syn)
                if ss not in terms:
                    terms[ss] = SYNONYM_WEIGHT
                    shown.setdefault(ss, syn)
        return terms, stems, shown

    def search(self, analysis_id: str, query: str, top_k: int = 10) -> Dict[str, Any]:
        t0 = time.time()
        idx = self._index(analysis_id)
        terms, ordered, shown = self._query_terms(query)
        raw = idx.score(terms)
        content = set(ordered)
        ranked: List[Tuple[float, _Doc, List[str]]] = []
        total_idf = sum(idx.idf.get(t, 0.0) for t in content) or 1.0
        for i, s in raw.items():
            d = idx.docs[i]
            matched_name = [t for t in d.name_words if t in content]
            # Coverage: share of the query (weighted by how rare each word is) found in this doc
            present = set(d.fields["name"]) | set(d.fields["path"]) | set(d.fields["doc"]) | set(d.fields["body"])
            coverage = sum(idx.idf.get(t, 0.0) for t in content if t in present) / total_idf
            s *= 0.4 + 0.6 * coverage
            # Usage prior: code many other files depend on is more often what people ask about
            s *= 1.0 + 0.06 * math.log1p(d.usage)
            # Names built from the query's own words, in order, are what was asked for
            # ("subscribe with selector" → subscribeWithSelector).
            if len(set(matched_name)) >= 2 and _in_order(ordered, d.name_words):
                s *= 1.5
            elif len(content) >= 1 and d.name_words and set(d.name_words) <= content:
                s *= 1.25
            s *= CATEGORY_FACTOR.get(d.category, 0.7) * TYPE_FACTOR.get(d.type, 1.0)
            ranked.append((s, d, matched_name))
        ranked.sort(key=lambda x: -x[0])

        results, seen = [], set()
        top = ranked[0][0] if ranked else 1.0
        for s, d, matched_name in ranked:
            key = (d.file, d.qualname, d.type)  # merge overloads of one method
            if key in seen:
                continue
            seen.add(key)
            results.append(self._result(d, s / top if top else 0.0, terms, matched_name, shown))
            if len(results) >= top_k:
                break
        return {
            "query": query,
            "analysis_id": analysis_id,
            "results": results,
            "synthesis": _synthesis(query, results),
            "latency_ms": int((time.time() - t0) * 1000),
            "indexed": len(idx.docs),
            "error": None,
        }

    @staticmethod
    def _result(d: _Doc, score: float, terms: Dict[str, float], matched_name: List[str],
                shown: Dict[str, str]) -> Dict[str, Any]:
        word = lambda t: shown.get(t, t)
        doc_hits = sorted({word(t) for t in d.fields["doc"] if t in terms})
        path_hits = sorted({t for t in d.fields["path"] if t in terms})
        reasons = []
        if matched_name:
            reasons.append("name matches " + ", ".join(dict.fromkeys(word(t) for t in matched_name)))
        if doc_hits:
            reasons.append("documentation mentions " + ", ".join(doc_hits[:4]))
        if path_hits and not matched_name:
            reasons.append("in " + d.file)
        if not reasons:
            reasons.append("code uses related terms")
        if d.category != "source":
            reasons.append(f"{d.category} file")
        snippet = _first_sentence(d.doc) or (d.body[:240] if d.body and d.type != "class" else None)
        return {
            "id": d.id,
            "name": d.qualname if d.type != "file" else d.file.rsplit("/", 1)[-1],
            "type": d.type,
            "filePath": d.file,
            "lineStart": d.line,
            "lineEnd": d.end,
            "lineNumber": d.line,
            "score": round(max(0.0, min(1.0, score)), 3),
            "snippet": snippet,
            "reason": "; ".join(reasons),
            "metadata": {"category": d.category},
        }


def _in_order(query_stems: List[str], name_words: List[str]) -> bool:
    it = iter(query_stems)
    hits = 0
    for w in name_words:
        for q in it:
            if q == w:
                hits += 1
                break
    return hits >= 2


def _first_sentence(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    m = re.search(r"(.+?[.!?])(\s|$)", text.replace("\n", " "))
    return (m.group(1) if m else text)[:240]


def _synthesis(query: str, results: List[Dict[str, Any]]) -> str:
    if not results:
        return f'Nothing in this repository matches "{query}". Try the names of functions, files or concepts in the code.'
    files = list(dict.fromkeys(r["filePath"] for r in results))
    top = results[0]
    loc = f"`{top['filePath']}`" + (f" (line {top['lineStart']})" if top.get("lineStart") else "")
    lines = [f"Best match: **`{top['name']}`** in {loc}."]
    if top.get("snippet"):
        lines.append(f"> {top['snippet']}")
    others = [r for r in results[1:5]]
    if others:
        lines.append("")
        lines.append("Also relevant:")
        lines.extend(f"- **`{r['name']}`** in `{r['filePath']}`" + (f":{r['lineStart']}" if r.get("lineStart") else "") for r in others)
    lines.append("")
    lines.append(f"{len(results)} results across {len(files)} file(s), ranked by matches in names, paths, documentation and code.")
    return "\n".join(lines)
