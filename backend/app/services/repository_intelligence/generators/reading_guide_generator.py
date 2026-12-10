import logging
from typing import Dict, Any, List, Set
from app.services.repository_intelligence.generators.base_generator import BaseGenerator
from app.services.repository_intelligence.generators._facts_text import describe_file

logger = logging.getLogger(__name__)

class ReadingGuideGenerator(BaseGenerator):
    """Generates onboarding guide using facts exclusively."""

    output_key = "readingGuide"

    def generate(self, facts: Dict[str, Any], context: Dict[str, Any] = None) -> Dict[str, Any]:
        entry_points = facts.get("entrypoints") or []
        hotspots = facts.get("hotspots") or {}
        all_files = facts.get("files") or []
        graph_metrics = facts.get("graph_metrics") or {}
        fan_in_map = graph_metrics.get("fan_in") or {}
        call_chains = facts.get("call_chains") or {}
        
        steps = []
        seen_paths: Set[str] = set()
        order = 1

        ep_desc = {(ep.get("path_abs") or ep.get("path") or ""): ep.get("description", "") for ep in entry_points}
        entry_chains = facts.get("entry_chains") or {}

        def get_role_description(name: str, path: str, is_primary: bool) -> str:
            chain = call_chains.get(path) or next((c for k, c in entry_chains.items() if k.startswith(path + "::")), None)
            text = describe_file(path, facts, ep_desc.get(path, ""), chain)
            return ("Start here. " + text) if is_primary else text

        # 1. Main entry points
        for ep in entry_points:
            ep_path_abs = ep.get("path_abs") or ep.get("path") or ""
            name = ep.get("name") or ep_path_abs.split("/")[-1]
            if ep.get("type") in ("main", "cli", "worker") and ep_path_abs not in seen_paths:
                call_chain = call_chains.get(ep_path_abs)
                steps.append({
                    "order": order,
                    "file": name,
                    "path": ep_path_abs,
                    "reason": get_role_description(name, ep_path_abs, order == 1),
                    "callChain": call_chain or None
                })
                seen_paths.add(ep_path_abs)
                order += 1
            if order > 2:
                break

        # 2. Hotspots
        sorted_files = sorted(
            hotspots.get("files", []), key=lambda x: x.get("dependencyCount", 0), reverse=True
        )
        for hs in sorted_files[:3]:
            path_abs = hs.get("path") or hs.get("name", "")
            name = path_abs.split("/")[-1]
            if path_abs not in seen_paths and name not in seen_paths:
                call_chain = call_chains.get(path_abs)
                steps.append({
                    "order": order,
                    "file": name,
                    "path": path_abs,
                    "reason": get_role_description(name, path_abs, False),
                    "callChain": call_chain or None
                })
                seen_paths.add(path_abs)
                seen_paths.add(name)
                order += 1
            if order > 4:
                break

        # 3. Config
        for f in all_files:
            path_abs = f.get("path") or ""
            name = path_abs.split("/")[-1]
            if "config" in name.lower() and path_abs not in seen_paths:
                steps.append({
                    "order": order,
                    "file": name,
                    "path": path_abs,
                    "reason": get_role_description(name, path_abs, False),
                    "callChain": None
                })
                seen_paths.add(path_abs)
                order += 1
                break

        est_und_pct = min(90, max(50, 45 + len(steps) * 10))
        return {
            "startHere": steps[:6],
            "estimatedUnderstandingPct": est_und_pct
        }
