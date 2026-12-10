import logging
from typing import Dict, Any, List, Protocol

logger = logging.getLogger(__name__)

class GraphRepositoryProtocol(Protocol):
    """Protocol defining the repository interface for Neo4j database data access."""
    
    def get_all_imports(self, analysis_id: str) -> List[Dict[str, Any]]:
        ...
        
    def get_all_files(self, analysis_id: str) -> List[Dict[str, Any]]:
        ...
        
    def get_all_functions(self, analysis_id: str) -> List[Dict[str, Any]]:
        ...
        
    def get_readme(self, analysis_id: str) -> str:
        ...

    def get_manifests(self, analysis_id: str) -> Dict[str, str]:
        ...
        
    def get_call_chain_for_file(self, analysis_id: str, rel_path: str) -> List[str]:
        ...


class Neo4jGraphRepository:
    """Handles all raw data access and Cypher queries against the Neo4j database."""

    def __init__(self, client):
        self.client = client

    def get_all_imports(self, analysis_id: str) -> List[Dict[str, Any]]:
        return self.client.run_query(
            "MATCH (f:File {analysis_id: $analysis_id})-[r:FILE_IMPORTS_MODULE]->(m) "
            "RETURN f.path AS file_path, m.name AS target_module",
            {"analysis_id": analysis_id},
        ) or []

    def get_all_files(self, analysis_id: str) -> List[Dict[str, Any]]:
        return self.client.run_query(
            "MATCH (f:File {analysis_id: $analysis_id}) "
            "WHERE f.exists_in_current_snapshot = true AND coalesce(f.category, 'source') = 'source' "
            "RETURN f.name AS name, f.path AS path, f.rel_path AS rel_path",
            {"analysis_id": analysis_id},
        ) or []

    def get_all_functions(self, analysis_id: str) -> List[Dict[str, Any]]:
        return self.client.run_query(
            "MATCH (fn:Function {analysis_id: $analysis_id}) "
            "RETURN fn.name AS name, fn.file_path AS file_path",
            {"analysis_id": analysis_id},
        ) or []

    def get_readme(self, analysis_id: str) -> str:
        results = self.client.run_query(
            "MATCH (r:Repository {analysis_id: $analysis_id}) "
            "RETURN coalesce(r.readme_content, '') AS readme_content LIMIT 1",
            {"analysis_id": analysis_id},
        )
        return (results[0].get("readme_content") or "").strip() if results else ""

    def get_manifests(self, analysis_id: str) -> Dict[str, str]:
        """Raw manifest files (package.json, pyproject.toml, pom.xml…) saved at analysis time."""
        results = self.client.run_query(
            "MATCH (r:Repository {analysis_id: $analysis_id}) "
            "RETURN r.manifest_json AS manifest_json LIMIT 1",
            {"analysis_id": analysis_id},
        )
        raw = (results[0].get("manifest_json") if results else None) or ""
        try:
            import json
            data = json.loads(raw) if raw else {}
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def get_call_chain_from_function(self, analysis_id: str, rel_path: str, function: str) -> List[str]:
        """Longest call path (up to 5 calls) starting at `function` in `rel_path`."""
        try:
            rows = self.client.run_query(
                """
                MATCH (f:File {analysis_id: $analysis_id, rel_path: $rel_path})-[:FILE_CONTAINS_FUNCTION]->(fn:Function {name: $function})
                MATCH p = (fn)-[:FUNCTION_CALLS_FUNCTION*1..5]->(:Function)
                RETURN [n IN nodes(p) | n.name] AS chain ORDER BY size(chain) DESC LIMIT 1
                """,
                {"analysis_id": analysis_id, "rel_path": rel_path, "function": function},
                timeout=20.0,
            )
            return [f"{n}()" for n in (rows[0]["chain"] if rows else [])]
        except Exception as exc:
            logger.warning("call chain from %s:%s failed: %s", rel_path, function, exc)
            return []

    def get_call_chain_from_file_top_level(self, analysis_id: str, rel_path: str) -> List[str]:
        """Longest call path starting from calls made at the top level of a script file."""
        try:
            rows = self.client.run_query(
                """
                MATCH (f:File {analysis_id: $analysis_id, rel_path: $rel_path})-[:FILE_CALLS_FUNCTION]->(fn:Function)
                OPTIONAL MATCH p = (fn)-[:FUNCTION_CALLS_FUNCTION*1..4]->(:Function)
                WITH fn, p ORDER BY coalesce(length(p), 0) DESC LIMIT 1
                RETURN CASE WHEN p IS NULL THEN [fn.name] ELSE [n IN nodes(p) | n.name] END AS chain
                """,
                {"analysis_id": analysis_id, "rel_path": rel_path},
                timeout=20.0,
            )
            return [f"{n}()" for n in (rows[0]["chain"] if rows else [])]
        except Exception as exc:
            logger.warning("top-level call chain for %s failed: %s", rel_path, exc)
            return []

    def get_public_api_chain(self, analysis_id: str) -> Dict[str, Any]:
        """For libraries: the longest call path that starts at a source function
        nothing else in the source calls (a public entry into the package)."""
        try:
            rows = self.client.run_query(
                """
                MATCH (ff:File {analysis_id: $analysis_id})-[:FILE_CONTAINS_FUNCTION]->(fn:Function)
                WHERE coalesce(ff.category, 'source') = 'source' AND ff.exists_in_current_snapshot = true
                  AND NOT EXISTS {
                    MATCH (caller:Function)-[:FUNCTION_CALLS_FUNCTION]->(fn)
                    MATCH (cf:File)-[:FILE_CONTAINS_FUNCTION]->(caller)
                    WHERE coalesce(cf.category, 'source') = 'source'
                  }
                MATCH p = (fn)-[:FUNCTION_CALLS_FUNCTION*2..5]->(:Function)
                RETURN ff.rel_path AS path, [n IN nodes(p) | n.name] AS chain
                ORDER BY size(chain) DESC LIMIT 1
                """,
                {"analysis_id": analysis_id},
                timeout=20.0,
            )
            if rows:
                return {"path": rows[0]["path"], "chain": [f"{n}()" for n in rows[0]["chain"]]}
        except Exception as exc:
            logger.warning("public API chain failed: %s", exc)
        return {}

    def get_call_chain_for_file(self, analysis_id: str, rel_path: str) -> List[str]:
        try:
            results = self.client.run_query(
                """
                MATCH (f:File {analysis_id: $analysis_id, path: $rel_path})
                -[:FILE_CONTAINS_FUNCTION]->(fn:Function {analysis_id: $analysis_id})
                MATCH p = (fn)-[:FUNCTION_CALLS_FUNCTION*1..3]->(callee:Function {analysis_id: $analysis_id})
                WHERE all(x in nodes(p) WHERE x.analysis_id = $analysis_id)
                RETURN [n in nodes(p) | n.name] AS chain
                ORDER BY size(chain) DESC
                LIMIT 15
                """,
                {"analysis_id": analysis_id, "rel_path": rel_path},
                timeout=20.0,
            )
            ignored = {"basename", "prefix", "logger", "exists", "len", "print", "tensor_to_numpy", "fast_check_ffmpeg", "partial_fields"}
            if results:
                for res in results:
                    chain = res.get("chain") or []
                    cleaned = []
                    seen = set()
                    for n in chain:
                        n_lower = n.lower()
                        if n_lower not in ignored and n not in seen:
                            cleaned.append(f"{n}()")
                            seen.add(n)
                    if len(cleaned) >= 1:
                        return cleaned[:4]
                chain = results[0].get("chain") or []
                return [f"{n}()" for n in chain if n and n.lower() not in ignored][:4]
        except Exception as exc:
            logger.debug("get_call_chain_for_file failed: %s", exc)
        return []
