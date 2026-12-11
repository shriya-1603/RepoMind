import logging
from typing import Dict, Any
from app.services.repository_intelligence.generators.base_generator import BaseGenerator

logger = logging.getLogger(__name__)

class HealthGenerator(BaseGenerator):
    """Generates senior engineer health score and penalty deductions."""

    output_key = "health"

    def generate(self, facts: Dict[str, Any], context: Dict[str, Any] = None) -> Dict[str, Any]:
        stats = facts.get("stats") or {}
        hotspots = facts.get("hotspots") or {}
        risk_areas = facts.get("risk_areas") or []
        functions = facts.get("functions") or []
        
        health_breakdown = []
        health_score = 100

        # 1. Circular Dependencies
        circular_area = next((r for r in risk_areas if r.get("type") == "circular_dependency"), None)
        if circular_area:
            nodes_list = circular_area.get("nodes", [])
            loop_files = [n.split(":")[-1].split("/")[-1] for n in nodes_list if n]
            if loop_files:
                label = f"Import cycle involving {', '.join(loop_files[:3])}"
            else:
                label = "Import cycle between source files"
            penalty = 10 if circular_area.get("severity") in ("high", "critical") else 3
            health_breakdown.append({"label": label, "penalty": penalty,
                                     "color": "#EF4444" if penalty >= 10 else "#F59E0B"})
            health_score -= penalty

        # 2. God modules
        god_file = None
        if hotspots.get("files"):
            for f in hotspots["files"][:2]:
                fan_in = f.get("dependencyCount", 0)
                if fan_in > 10:
                    god_file = f
                    break
        if god_file:
            g_path = god_file.get("path") or god_file.get("name") or ""
            g_name = g_path.split("/")[-1]
            label = f"Highly depended-on file ({g_name}: used by {god_file.get('dependencyCount', 0)} files)"
            health_breakdown.append({"label": label, "penalty": 8, "color": "#F97316"})
            health_score -= 8

        # 3. Large utility module
        communities = facts.get("communities") or {}
        large_util_key = None
        for key, files in communities.items():
            if ("utils" in key.lower() or "helper" in key.lower() or "common" in key.lower()) and len(files) > 2:
                large_util_key = key
                break
        if large_util_key:
            files_list = communities[large_util_key]
            fn_count = len([fn for fn in functions if large_util_key in (fn.get("file_path") or "")])
            label = f"Large utility area ({large_util_key}: {len(files_list)} files"
            label += f", {fn_count} functions)" if fn_count else ")"
            health_breakdown.append({"label": label, "penalty": 5, "color": "#EAB308"})
            health_score -= 5

        # 4. Deep dependency chain
        deep_chain = next((r for r in risk_areas if r.get("type") == "inheritance_chain"), None)
        if deep_chain:
            evs = [e.split(":")[-1] for e in deep_chain.get("evidence", []) if "class:" in e]
            if len(evs) >= 2:
                chain_str = " -> ".join(evs[:3])
                label = f"Deep Inheritance Chain ({chain_str})"
            else:
                label = "Deep inheritance chain detected in class schemas"
            health_breakdown.append({"label": label, "penalty": 4, "color": "#3B82F6"})
            health_score -= 4

        health_score = max(30, min(100, health_score))

        return {
            "healthScore": health_score,
            "healthBreakdown": health_breakdown
        }
