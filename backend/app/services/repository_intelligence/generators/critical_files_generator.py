import logging
from typing import Dict, Any, List
from app.services.repository_intelligence.generators.base_generator import BaseGenerator
from app.services.repository_intelligence.generators._facts_text import functions_per_file

logger = logging.getLogger(__name__)

class CriticalFilesGenerator(BaseGenerator):
    """Generates the blast radius reasons for modification of high fan-in hotspots."""

    output_key = "criticalFiles"

    def generate(self, facts: Dict[str, Any], context: Dict[str, Any] = None) -> List[Dict[str, Any]]:
        hotspots = facts.get("hotspots") or {}
        stats = facts.get("stats") or {}
        total_files = max(1, stats.get("files", 1))
        total_fns = max(1, stats.get("functions", 1))
        
        critical = []
        seen = set()

        sorted_files = sorted(hotspots.get("files", []), key=lambda x: x.get("dependencyCount", 0), reverse=True)
        for hs in sorted_files:
            path_abs = hs.get("path") or hs.get("name") or ""
            name = path_abs.split("/")[-1]
            if not path_abs or path_abs in seen:
                continue
            seen.add(path_abs)

            fan_in = hs.get("dependencyCount", 0)
            own_fns = functions_per_file(facts).get(path_abs, 0)
            affected_fns = own_fns
            affected_mods = min(fan_in, total_files)
            execution_pct = min(99, int(fan_in / total_files * 100)) if fan_in > 0 else None
            reason = (f"{fan_in} of {total_files} source files import it or call into it, so a change to it "
                      f"can affect all of them. It defines {own_fns} function{'s' if own_fns != 1 else ''}.")

            critical.append({
                "name": name,
                "path": path_abs,
                "fanIn": fan_in,
                "affectedFunctions": affected_fns,
                "affectedModules": affected_mods,
                "executionPct": execution_pct,
                "reason": reason
            })
            if len(critical) >= 5:
                break

        return critical
