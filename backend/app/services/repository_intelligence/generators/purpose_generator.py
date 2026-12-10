from typing import Dict, Any
from app.services.repository_intelligence.generators.base_generator import BaseGenerator
from app.services.repository_intelligence.facts.manifest_facts import readme_summary, readme_tagline, readme_title


class PurposeGenerator(BaseGenerator):
    """What the repository is, in the project's own words: the manifest
    description and the README's opening prose (badges, HTML and language
    bars stripped). No template sentence is prepended."""

    output_key = "projectPurpose"
    requires = ["domain"]

    def generate(self, facts: Dict[str, Any], context: Dict[str, Any] = None) -> Dict[str, Any]:
        manifest = facts.get("manifest") or {}
        readme = facts.get("readme") or ""

        parts, evidence = [], []
        description = (manifest.get("description") or "").strip()
        if description:
            parts.append(description.rstrip(".") + ".")
            evidence.append(f"Description in {manifest.get('description_source', 'manifest')}")

        if not description:
            title = readme_title(readme)
            if title:
                parts.append(title.rstrip(".") + ".")
                evidence.append("README title")
        tagline = readme_tagline(readme)
        intro = readme_summary(readme)
        for text, label in ((tagline, "README tagline"), (intro, "README introduction")):
            if text and not any(text.lower()[:40] in p.lower() for p in parts):
                parts.append(text if text.endswith((".", "!", "?")) else text + ".")
                evidence.append(label)

        if not parts:
            return {
                "title": "Project Purpose & Core Goals",
                "description": "The repository has no README introduction or manifest description to say what it is for.",
                "confidence": 20,
                "evidence": ["No manifest description or README prose found"],
            }

        return {
            "title": "Project Purpose & Core Goals",
            "description": " ".join(parts[:3]),
            "confidence": 90 if description else 75,
            "evidence": evidence,
        }
