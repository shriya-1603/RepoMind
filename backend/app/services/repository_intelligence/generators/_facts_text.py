"""Small helpers that turn measured facts into plain sentences (no templates)."""
from typing import Any, Dict


def fan_in_map(facts: Dict[str, Any]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for h in (facts.get("hotspots") or {}).get("files", []) or []:
        p = h.get("path") or h.get("name") or ""
        if p:
            out[p] = h.get("dependencyCount", 0)
    return out


def functions_per_file(facts: Dict[str, Any]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for fn in facts.get("functions") or []:
        p = fn.get("file_path") or ""
        out[p] = out.get(p, 0) + 1
    return out


def describe_file(path: str, facts: Dict[str, Any], entry_desc: str = "", chain=None) -> str:
    total = max(1, (facts.get("stats") or {}).get("files", 1))
    parts = []
    if entry_desc:
        parts.append(entry_desc.rstrip(".") + ".")
    n = fan_in_map(facts).get(path)
    if n:
        parts.append(f"Imported or called by {n} of {total} source files ({n / total:.0%}).")
    f = functions_per_file(facts).get(path)
    if f:
        parts.append(f"Defines {f} function{'s' if f != 1 else ''}.")
    if chain and len(chain) >= 2:
        parts.append("Calls lead to " + " → ".join(chain[1:4]) + ".")
    return " ".join(parts) or "Listed because of its position in the import graph."
