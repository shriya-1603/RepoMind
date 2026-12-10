from typing import Dict, Any, List
from app.services.repository_intelligence.generators.base_generator import BaseGenerator
from app.services.repository_intelligence.facts.manifest_facts import known_dependencies


class TechnologyGenerator(BaseGenerator):
    """External frameworks and services the project depends on, from its
    manifest's runtime dependencies (falling back to imported packages)."""

    output_key = "integrations"

    def generate(self, facts: Dict[str, Any], context: Dict[str, Any] = None) -> List[Dict[str, Any]]:
        manifest = facts.get("manifest") or {}
        deps = list(manifest.get("dependencies") or [])
        source = ", ".join(manifest.get("sources") or []) or "imports"
        if not deps:
            imports = facts.get("imports") or []
            deps = sorted({
                (imp.get("target_module") or imp.get("imported_module") or "").split(".")[0]
                for imp in imports
            } - {""})

        detected: List[Dict[str, Any]] = []
        for k in known_dependencies(deps):
            detected.append({
                "title": k["name"],
                "description": k["category_label"],
                "evidence": [f"'{k['dependency']}' listed in {source}"],
            })

        known_keys = {k["dependency"] for k in known_dependencies(deps)}
        others = [d for d in deps if d not in known_keys]
        if others and manifest.get("dependencies"):
            detected.append({
                "title": f"{len(others)} other dependenc{'y' if len(others) == 1 else 'ies'}",
                "description": ", ".join(others[:12]) + (" …" if len(others) > 12 else ""),
                "evidence": [f"Runtime dependencies in {source}"],
            })

        if not detected:
            detected.append({
                "title": "No external dependencies declared",
                "description": "No runtime dependencies were found in a manifest, and no well-known framework is imported.",
                "evidence": ["Checked package.json / pyproject.toml / requirements.txt / setup.py / pom.xml / build.gradle"],
            })
        return detected
