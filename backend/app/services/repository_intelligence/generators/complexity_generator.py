import logging
from typing import Dict, Any
from app.services.repository_intelligence.generators.base_generator import BaseGenerator

logger = logging.getLogger(__name__)


class ComplexityGenerator(BaseGenerator):
    """Coupling summary from measured counts only."""

    output_key = "complexity"

    def generate(self, facts: Dict[str, Any], context: Dict[str, Any] = None) -> Dict[str, Any]:
        stats = facts.get("stats") or {}
        hotspots = facts.get("hotspots") or {}
        files = max(1, stats.get("files", 1))
        imports = stats.get("imports", 0)
        functions = stats.get("functions", 0)
        per_file = round(imports / files, 1)
        level = "High" if per_file >= 10 else "Moderate" if per_file >= 4 else "Low"

        parts = [f"Source files average {per_file} import statements and {round(functions / files, 1)} functions each."]
        evidence = [f"{imports} import statements across {files} source files"]
        if hotspots.get("files"):
            top = hotspots["files"][0]
            n = top.get("dependencyCount", 0)
            name = (top.get("path") or top.get("name") or "").split("/")[-1]
            parts.append(f"The most shared file, {name}, is used by {n} files ({n / files:.0%}).")
            evidence.append(f"{name}: {n} dependents")
        cycles = [r for r in facts.get("risk_areas") or [] if r.get("type") == "circular_dependency"]
        if cycles:
            parts.append("There are import cycles (see risk areas).")

        return {
            "title": f"{level} coupling ({per_file} imports per file)",
            "description": " ".join(parts),
            "evidence": evidence,
        }
