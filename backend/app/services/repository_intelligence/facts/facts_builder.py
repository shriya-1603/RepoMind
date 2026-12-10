import logging
from app.services.repository_intelligence.facts.manifest_facts import parse_manifests
from typing import Dict, Any, List
from app.services.repository_intelligence.facts.graph_analyzer import GraphAnalyzer
from app.services.repository_intelligence.facts.graph_repository import GraphRepositoryProtocol

logger = logging.getLogger(__name__)

class FactsBuilder:
    """Builds a canonical, unified JSON containing all raw facts about the repository using a repository interface."""

    @staticmethod
    def build_facts(
        graph_repo: GraphRepositoryProtocol,
        analysis_id: str,
        overview: Dict[str, Any],
        entry_points: List[Dict[str, Any]],
        hotspots: Dict[str, Any],
        risk_areas: List[Dict[str, Any]],
        risk_score: int
    ) -> Dict[str, Any]:
        """Queries the GraphRepositoryProtocol and compiles all deterministic attributes into a facts dictionary."""
        
        # 1. Fetch raw records from graph repository
        all_imports = graph_repo.get_all_imports(analysis_id)
        all_files = graph_repo.get_all_files(analysis_id)
        all_functions = graph_repo.get_all_functions(analysis_id)
        readme_content = graph_repo.get_readme(analysis_id)
        manifest_getter = getattr(graph_repo, "get_manifests", None)
        manifests = parse_manifests(manifest_getter(analysis_id) if manifest_getter else {})

        # 2. Extract call chains
        # Only the reading guide uses call chains, and only for entry points and
        # the top hotspot files, so query just those. (One query per file took
        # minutes on repositories with thousands of files.)
        chain_paths = []
        for ep in entry_points or []:
            chain_paths.append(ep.get("path_abs") or ep.get("path") or "")
        for hs in (hotspots or {}).get("files", [])[:5]:
            chain_paths.append(hs.get("path") or hs.get("name") or "")
        call_chains = {}
        for path_abs in dict.fromkeys(p for p in chain_paths if p):
            call_chains[path_abs] = graph_repo.get_call_chain_for_file(analysis_id, path_abs)

        # Entry points with a known function (manifest scripts, main functions)
        # trace from that function; script files trace from their top-level calls.
        entry_chains = {}
        for ep in entry_points or []:
            path = ep.get("path_abs") or ep.get("path") or ""
            fn = ep.get("function")
            chain = []
            if fn and hasattr(graph_repo, "get_call_chain_from_function"):
                chain = graph_repo.get_call_chain_from_function(analysis_id, path, fn)
            if len(chain) < 2 and hasattr(graph_repo, "get_call_chain_from_file_top_level"):
                chain = graph_repo.get_call_chain_from_file_top_level(analysis_id, path) or chain
            if chain:
                entry_chains[f"{path}::{fn or ''}"] = chain
        public_chain = {}
        if not any(len(c) >= 2 for c in entry_chains.values()) and hasattr(graph_repo, "get_public_api_chain"):
            public_chain = graph_repo.get_public_api_chain(analysis_id)

        # 3. Calculate graph metrics and communities
        graph_metrics = GraphAnalyzer.calculate_metrics(all_files, all_imports, risk_areas)
        communities = GraphAnalyzer.detect_communities(all_files, all_imports)

        facts = {
            "stats": {
                "files": overview.get("files", 0),
                "classes": overview.get("classes", 0),
                "functions": overview.get("functions", 0),
                "imports": overview.get("imports", 0),
                "risk_score": risk_score
            },
            "files": all_files,
            "imports": all_imports,
            "functions": all_functions,
            "readme": readme_content or "",
            "manifest": manifests,
            "entrypoints": entry_points,
            "hotspots": hotspots,
            "risk_areas": risk_areas,
            "graph_metrics": graph_metrics,
            "communities": communities,
            "call_chains": call_chains,
            "entry_chains": entry_chains,
            "public_chain": public_chain
        }
        return facts
