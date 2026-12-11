import logging
from typing import Dict, Any, List
from app.services.repository_intelligence.generators.base_generator import BaseGenerator

logger = logging.getLogger(__name__)


class ObservationsGenerator(BaseGenerator):
    """Observations stated only as measured facts."""

    output_key = "observations"

    def generate(self, facts: Dict[str, Any], context: Dict[str, Any] = None) -> List[Dict[str, Any]]:
        hotspots = facts.get("hotspots") or {}
        risk_areas = facts.get("risk_areas") or []
        communities = facts.get("communities") or {}
        total = max(1, (facts.get("stats") or {}).get("files", 1))
        observations: List[Dict[str, Any]] = []

        if hotspots.get("files"):
            top = hotspots["files"][0]
            n = top.get("dependencyCount", 0)
            path = top.get("path") or top.get("name") or ""
            if n > 0:
                observations.append({
                    "title": f"Most depended-on file: {path.split('/')[-1]}",
                    "description": f"{n} of {total} source files ({n / total:.0%}) import it or call into it.",
                    "evidence": [path],
                })

        if communities:
            sizes = sorted(((d, len(set(fs))) for d, fs in communities.items()), key=lambda kv: -kv[1])
            top3 = ", ".join(f"{d or '(root)'} ({n})" for d, n in sizes[:3])
            observations.append({
                "title": f"Code spread across {len(sizes)} folder{'' if len(sizes) == 1 else 's'}",
                "description": f"Largest folders by source files: {top3}.",
                "evidence": [f"{len(sizes)} folders contain source files"],
            })

        cycles = [r for r in risk_areas if r.get("type") == "circular_dependency"]
        if cycles:
            nodes = [str(n) for n in cycles[0].get("nodes", [])]
            observations.append({
                "title": "Import cycles",
                "description": f"Files that import each other in a loop: {', '.join(n.split('/')[-1] for n in nodes[:4])}.",
                "evidence": nodes[:4],
            })
        return observations[:3]
