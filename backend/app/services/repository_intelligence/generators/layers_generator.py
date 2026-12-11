import logging
from typing import Dict, Any, List
from app.services.repository_intelligence.generators.base_generator import BaseGenerator

logger = logging.getLogger(__name__)

class LayersGenerator(BaseGenerator):
    """Clusters folders and modules dynamically to construct architectural layers."""

    output_key = "repositoryLayers"

    def generate(self, facts: Dict[str, Any], context: Dict[str, Any] = None) -> List[Dict[str, Any]]:
        communities = facts.get("communities") or {}
        layers = []

        funcs_by_dir: Dict[str, int] = {}
        for fn in facts.get("functions") or []:
            d = (fn.get("file_path") or "").rsplit("/", 1)[0] if "/" in (fn.get("file_path") or "") else ""
            funcs_by_dir[d] = funcs_by_dir.get(d, 0) + 1
        for cluster_dir, filenames in sorted(communities.items(), key=lambda kv: -len(set(kv[1]))):
            if not filenames:
                continue
            unique_files = list(dict.fromkeys(filenames))
            label = cluster_dir if cluster_dir not in ("", "core", "(repository root)") else "Repository root"
            n_fn = funcs_by_dir.get(cluster_dir, 0)
            layers.append({
                "name": f"{label}/" if label != "Repository root" else label,
                "description": f"{len(unique_files)} source file{'s' if len(unique_files) != 1 else ''}"
                               + (f", {n_fn} functions" if n_fn else "") + ".",
                "components": unique_files[:4],
            })
        return layers[:6]


