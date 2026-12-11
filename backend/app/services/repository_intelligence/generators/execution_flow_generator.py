import logging
from typing import Dict, Any, List
from app.services.repository_intelligence.generators.base_generator import BaseGenerator

logger = logging.getLogger(__name__)


class ExecutionFlowGenerator(BaseGenerator):
    """The runtime path, built only from real FUNCTION_CALLS_FUNCTION chains.

    Order of preference:
      1. an entry point the project declares (package.json bin/main,
         [project.scripts], Cargo binary) or a `main` function;
      2. an entry file found by name (main.ts, app.py, cli.py…);
      3. for libraries: the longest path from a public function that nothing
         else in the package calls — labelled as such.
    """

    output_key = "executionFlow"

    def generate(self, facts: Dict[str, Any], context: Dict[str, Any] = None) -> Dict[str, Any]:
        entry_points = facts.get("entrypoints") or []
        entry_chains = facts.get("entry_chains") or {}
        call_chains = facts.get("call_chains") or {}

        for ep in entry_points:
            path = ep.get("path_abs") or ep.get("path") or ""
            fn = ep.get("function")
            chain = [c for c in (entry_chains.get(f"{path}::{fn or ''}") or call_chains.get(path) or []) if c]
            if len(chain) < 2:
                continue
            file_name = path.split("/")[-1]
            start = f"{file_name}" + (f" · {fn}()" if fn else "")
            steps: List[Dict[str, Any]] = [{
                "step": f"Entry point → {start}",
                "evidence": [ep.get("description") or f"{file_name} is an entry file"],
            }]
            prev = start
            for c in chain[1:] if fn and chain and chain[0].rstrip("()") == fn else chain:
                steps.append({"step": f"Calls → {c}", "evidence": [f"Call edge from {prev}"]})
                prev = c
            return {"flow": steps, "confidence": 85, "reconstructed": True}

        public = facts.get("public_chain") or {}
        chain = public.get("chain") or []
        if len(chain) >= 2:
            path = public.get("path", "")
            steps = [{
                "step": f"Longest internal call chain → {chain[0]} in {path.split('/')[-1]}",
                "evidence": ["This is a library with no runtime entry point, so there is no single execution path. "
                             "Shown instead: the longest chain of calls inside the package, starting from a function "
                             "nothing else in the package calls."],
            }]
            prev = chain[0]
            for c in chain[1:]:
                steps.append({"step": f"Calls → {c}", "evidence": [f"Call edge from {prev}"]})
                prev = c
            return {"flow": steps, "confidence": 60, "reconstructed": True}

        return {
            "flow": [{
                "step": "No runtime path could be traced.",
                "evidence": ["No declared entry point, main function or public call chain was found in the call graph."],
            }],
            "confidence": 30,
            "reconstructed": False,
        }
