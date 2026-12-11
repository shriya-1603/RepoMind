from typing import Dict, Any, List
from app.services.repository_intelligence.generators.base_generator import BaseGenerator
from app.services.repository_intelligence.facts.manifest_facts import known_dependencies


class DomainGenerator(BaseGenerator):
    """What kind of software this is, from declared dependencies, CLI entry
    points and imports. Says 'Unknown' instead of defaulting to a guess."""

    output_key = "domain"

    def generate(self, facts: Dict[str, Any], context: Dict[str, Any] = None) -> Dict[str, Any]:
        manifest = facts.get("manifest") or {}
        deps = [d.lower() for d in (manifest.get("dependencies") or [])]
        imports = facts.get("imports") or []
        import_roots = {
            (imp.get("target_module") or imp.get("imported_module") or "").split(".")[0].split("/")[0].lower()
            for imp in imports
        }
        import_roots.discard("")
        known = known_dependencies(deps + sorted(import_roots))
        cats = {k["category"] for k in known}
        names = {k["category"]: k["name"] for k in known}

        labels: List[str] = []
        evidence: List[str] = []
        if "mcp" in cats:
            labels.append("MCP server / AI agent tooling")
            evidence.append(f"Depends on {names['mcp']}")
        if "web_server" in cats:
            labels.append("Web framework or service")
            evidence.append(f"Depends on {names['web_server']}")
        elif "http_server" in cats:
            http = sorted(k["name"] for k in known if k["category"] == "http_server")
            labels.append("Web framework or service")
            evidence.append("Built on HTTP server components: " + ", ".join(http[:4]))
        if "frontend" in cats:
            labels.append("Web frontend")
            evidence.append(f"Depends on {names['frontend']}")
        if manifest.get("bins") or "cli" in cats:
            labels.append("Command-line tool")
            if manifest.get("bins"):
                evidence.append("Declares CLI command(s): " + ", ".join(manifest["bins"][:3]))
            else:
                evidence.append(f"Depends on {names['cli']}")
        if "ml" in cats:
            labels.append("Machine learning")
            evidence.append(f"Depends on {names['ml']}")
        elif "data" in cats and not labels:
            labels.append("Data processing")
            evidence.append(f"Depends on {names['data']}")

        if not labels and manifest.get("sources"):
            labels.append("Library")
            evidence.append("Has a package manifest but no server, CLI or UI dependency")

        if not labels:
            return {"domain": "Unknown", "confidence": 0, "language": "uncertain",
                    "evidence": ["No manifest or framework dependency found"]}

        confidence = 90 if manifest.get("sources") else 70
        return {
            "domain": " · ".join(labels[:3]),
            "confidence": confidence,
            "language": "definite" if confidence >= 80 else "tentative",
            "evidence": evidence,
        }
