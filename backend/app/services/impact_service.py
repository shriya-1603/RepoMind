"""Impact analysis: what depends on a file, class or function.

Only real dependency edges are followed, against their direction:

* function  ← callers            (FUNCTION_CALLS_FUNCTION, FILE_CALLS_FUNCTION)
* class     ← instantiations, callers of its methods, subclasses
* file      ← importers          (FILE_IMPORTS_FILE) and callers of its code

Every dependent carries the hop at which it was reached (1 = direct). The
result is a static lower bound: calls made through dynamic dispatch, reflection
or untyped receivers that the parser could not resolve are not included.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

MAX_HOPS = 3
MAX_FRONTIER = 2000      # nodes expanded per hop, keeps huge repos bounded
MAX_RESULTS = 1000

_DYNAMIC_LANGS = {"python", "javascript", "typescript", "js", "ts", "ruby", "php"}


# Functions, classes and current files of one analysis, label by label (an
# unlabelled MATCH would scan every node of every analysis).
_LABELLED_MATCH = """
CALL {{
  MATCH (n:Function {{analysis_id: $aid}}) WHERE {where}
  OPTIONAL MATCH (f:File {{analysis_id: $aid}})-[:FILE_CONTAINS_FUNCTION]->(n)
  RETURN n.id AS id, 'Function' AS label, n.name AS name, null AS rel_path,
         coalesce(n.file_path, f.rel_path) AS file_path, n.line_number AS line,
         coalesce(f.category, 'source') AS category, coalesce(f.language, '') AS language
  UNION ALL
  MATCH (n:Class {{analysis_id: $aid}}) WHERE {where}
  OPTIONAL MATCH (f:File {{analysis_id: $aid}})-[:FILE_CONTAINS_CLASS]->(n)
  RETURN n.id AS id, 'Class' AS label, n.name AS name, null AS rel_path,
         coalesce(n.file_path, f.rel_path) AS file_path, n.line_number AS line,
         coalesce(f.category, 'source') AS category, coalesce(f.language, '') AS language
  UNION ALL
  MATCH (n:File {{analysis_id: $aid}})
  WHERE coalesce(n.exists_in_current_snapshot, true) AND ({where})
  RETURN n.id AS id, 'File' AS label, null AS name, n.rel_path AS rel_path,
         n.rel_path AS file_path, null AS line, coalesce(n.category, 'source') AS category,
         coalesce(n.language, '') AS language
}}
"""


class ImpactService:
    def __init__(self, client):
        self._client = client

    # ── target lookup ────────────────────────────────────────────────────

    def find_target(self, analysis_id: str, target: str) -> Optional[Dict[str, Any]]:
        """Resolve a node id, or an exact file path / symbol name.

        Exact matches only, never substring: an id (`func:…`, `class:…`,
        `file:…`) wins, then a file path, then a qualified `Class.method`, then
        a plain name. Among several matches, source files win over tests and
        a function over a class of the same name is not guessed: candidates
        are returned so the caller can ask the user to pick.
        """
        target = (target or "").strip()
        if not target:
            return None
        rows = self._client.run_query(
            _LABELLED_MATCH.format(where="n.id = $t OR n.rel_path = $t OR n.name = $t OR n.id ENDS WITH (':' + $t)")
            + " RETURN id, label, name, rel_path, file_path, line, category, language LIMIT 50",
            {"aid": analysis_id, "t": target},
        )
        if not rows:
            return None
        exact_id = [r for r in rows if r["id"] == target]
        if exact_id:
            return self._node(exact_id[0])

        def rank(r):
            return (
                0 if r.get("rel_path") == target else 1,
                0 if r.get("category") == "source" else 1,
                {"Function": 0, "Class": 1, "File": 2}.get(r.get("label"), 3),
            )
        rows.sort(key=rank)
        best = self._node(rows[0])
        best["alternatives"] = [self._node(r) for r in rows[1:10]]
        return best

    def search_targets(self, analysis_id: str, q: str, limit: int = 20) -> List[Dict[str, Any]]:
        """Type-ahead: files, classes and functions whose name or path matches."""
        q = (q or "").strip()
        if len(q) < 2:
            return []
        rows = self._client.run_query(
            _LABELLED_MATCH.format(
                where="toLower(coalesce(n.name, '')) CONTAINS toLower($q) OR toLower(coalesce(n.rel_path, '')) CONTAINS toLower($q)")
            + """
            WITH id, label, name, rel_path, file_path, line, category, language,
                 toLower(coalesce(name, last(split(rel_path, '/')))) AS nm
            RETURN id, label, name, rel_path, file_path, line, category, language
            ORDER BY CASE WHEN nm = toLower($q) THEN 0 WHEN nm STARTS WITH toLower($q) THEN 1 ELSE 2 END,
                     CASE category WHEN 'source' THEN 0 ELSE 1 END, size(nm)
            LIMIT $limit
            """,
            {"aid": analysis_id, "q": q, "limit": limit},
        )
        return [self._node(r) for r in rows]

    # ── traversal ────────────────────────────────────────────────────────

    def analyze(self, analysis_id: str, target: str) -> Optional[Dict[str, Any]]:
        node = self.find_target(analysis_id, target)
        if not node:
            return None
        kind = node["type"]
        if kind == "file":
            seeds, subclasses = self._file_seeds(analysis_id, node["id"]), []
        elif kind == "class":
            seeds, subclasses = self._class_seeds(analysis_id, node["id"])
        else:
            seeds, subclasses = self._function_seeds(analysis_id, node), []

        callers = self._expand_callers(analysis_id, seeds, exclude={node["id"]})
        importers = self._importers(analysis_id, node) if kind == "file" else []

        # Files affected: where the callers live, plus importers of a target file
        files: Dict[str, Dict[str, Any]] = {}
        for c in callers + subclasses:
            fp = c.get("filePath")
            if fp and fp != node.get("filePath"):
                prev = files.get(fp)
                if not prev or c["hop"] < prev["hop"]:
                    files[fp] = {"path": fp, "hop": c["hop"], "reason": "calls", "category": c.get("category", "source")}
        for imp in importers:
            prev = files.get(imp["path"])
            if not prev or imp["hop"] < prev["hop"]:
                files[imp["path"]] = imp
        dep_files = sorted(files.values(), key=lambda f: (f["hop"], f["category"] != "source", f["path"]))

        direct = [c for c in callers if c["hop"] == 1]
        language = (node.get("language") or "").lower()
        return {
            "source": "neo4j",
            "targetNode": node,
            "callers": callers[:MAX_RESULTS],
            "subclasses": subclasses,
            "dependentFiles": dep_files[:MAX_RESULTS],
            "counts": {
                "directCallers": len(direct),
                "indirectCallers": len(callers) - len(direct),
                "subclasses": len(subclasses),
                "dependentFiles": len(dep_files),
                "dependentSourceFiles": sum(1 for f in dep_files if f["category"] == "source"),
                "testFiles": sum(1 for f in dep_files if f["category"] == "test"),
            },
            "maxHops": MAX_HOPS,
            # Dynamic languages: calls through untyped receivers may be missed.
            "isLowerBound": language in _DYNAMIC_LANGS or kind != "file",
            "language": language,
        }

    def _function_seeds(self, aid: str, node: Dict[str, Any]) -> List[str]:
        seeds = [node["id"]]
        # A constructor is called by instantiating its class.
        rows = self._client.run_query(
            """
            MATCH (c:Class {analysis_id: $aid})-[:CLASS_CONTAINS_FUNCTION]->(fn:Function {id: $id, analysis_id: $aid})
            WHERE fn.name IN ['__init__', 'constructor', c.name]
            RETURN c.id AS id
            """,
            {"aid": aid, "id": node["id"]},
        )
        seeds += [r["id"] for r in rows]
        return seeds

    def _class_seeds(self, aid: str, class_id: str) -> Tuple[List[str], List[Dict[str, Any]]]:
        methods = self._client.run_query(
            "MATCH (c:Class {id: $id, analysis_id: $aid})-[:CLASS_CONTAINS_FUNCTION]->(m:Function) RETURN m.id AS id",
            {"aid": aid, "id": class_id},
        )
        subs = self._client.run_query(
            """
            MATCH p=(s:Class {analysis_id: $aid})-[:CLASS_INHERITS_CLASS*1..3]->(c:Class {id: $id, analysis_id: $aid})
            OPTIONAL MATCH (f:File {analysis_id: $aid})-[:FILE_CONTAINS_CLASS]->(s)
            RETURN DISTINCT s.id AS id, 'Class' AS label, s.name AS name, coalesce(s.file_path, f.rel_path) AS file_path,
                   s.line_number AS line, coalesce(f.category, 'source') AS category, min(length(p)) AS hop
            """,
            {"aid": aid, "id": class_id},
        )
        subclasses = [{**self._node(r), "hop": r["hop"], "via": "inherits"} for r in subs]
        return [class_id] + [m["id"] for m in methods], subclasses

    def _file_seeds(self, aid: str, file_id: str) -> List[str]:
        rows = self._client.run_query(
            """
            MATCH (f:File {id: $id, analysis_id: $aid})-[:FILE_CONTAINS_FUNCTION|FILE_CONTAINS_CLASS]->(n)
            RETURN n.id AS id
            """,
            {"aid": aid, "id": file_id},
        )
        return [r["id"] for r in rows]

    def _expand_callers(self, aid: str, seeds: Iterable[str], exclude: Set[str]) -> List[Dict[str, Any]]:
        """Breadth-first walk up the call graph, MAX_HOPS levels."""
        seen: Set[str] = set(seeds) | set(exclude)
        frontier = list(dict.fromkeys(seeds))
        found: List[Dict[str, Any]] = []
        for hop in range(1, MAX_HOPS + 1):
            if not frontier:
                break
            rows = self._client.run_query(
                """
                UNWIND $ids AS tid
                CALL {
                  WITH tid MATCH (t:Function {id: tid}) RETURN t
                  UNION
                  WITH tid MATCH (t:Class {id: tid}) RETURN t
                }
                MATCH (caller)-[r:FUNCTION_CALLS_FUNCTION|FILE_CALLS_FUNCTION]->(t)
                WHERE caller:Function OR caller:File OR caller:Class
                OPTIONAL MATCH (f:File {analysis_id: $aid})-[:FILE_CONTAINS_FUNCTION|FILE_CONTAINS_CLASS]->(caller)
                RETURN caller.id AS id, labels(caller)[0] AS label, caller.name AS name, caller.rel_path AS rel_path,
                       coalesce(caller.file_path, f.rel_path, caller.rel_path) AS file_path, caller.line_number AS line,
                       coalesce(f.category, caller.category, 'source') AS category,
                       coalesce(f.language, caller.language, '') AS language,
                       collect(DISTINCT t.id)[0] AS via, collect(DISTINCT r.confidence)[0] AS confidence
                """,
                {"aid": aid, "ids": frontier[:MAX_FRONTIER]},
            )
            nxt = []
            for r in rows:
                if r["id"] in seen:
                    continue
                seen.add(r["id"])
                found.append({**self._node(r), "hop": hop, "via": r.get("via"),
                              "confidence": r.get("confidence") or "HIGH"})
                if r["label"] == "Function":
                    nxt.append(r["id"])
            frontier = nxt
        found.sort(key=lambda c: (c["hop"], c.get("category") != "source", c.get("filePath") or "", c.get("label") or ""))
        return found

    def _importers(self, aid: str, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        rows = self._client.run_query(
            """
            MATCH p=(g:File {analysis_id: $aid})-[:FILE_IMPORTS_FILE*1..3]->(f:File {id: $id, analysis_id: $aid})
            WHERE g <> f
            RETURN g.rel_path AS path, min(length(p)) AS hop, coalesce(g.category, 'source') AS category
            """,
            {"aid": aid, "id": node["id"]},
        )
        return [{"path": r["path"], "hop": r["hop"], "reason": "imports", "category": r["category"]} for r in rows]

    # ── formatting ───────────────────────────────────────────────────────

    @staticmethod
    def _node(r: Dict[str, Any]) -> Dict[str, Any]:
        label = r.get("label") or ""
        kind = {"Function": "function", "Class": "class", "File": "file"}.get(label, label.lower())
        node_id = r.get("id") or ""
        if kind == "file":
            display = r.get("rel_path") or node_id.split(":", 2)[-1]
        else:
            # func:<aid>:<path>:<Class.name>[#line] → Class.name
            tail = node_id.split(":", 3)[-1] if node_id.count(":") >= 3 else (r.get("name") or "")
            display = tail.split("#")[0] or (r.get("name") or "")
        return {
            "id": node_id,
            "type": kind,
            "label": display,
            "name": r.get("name") or display.split("/")[-1],
            "filePath": r.get("file_path") or r.get("rel_path") or "",
            "line": r.get("line"),
            "category": r.get("category") or "source",
            "language": r.get("language") or "",
        }
