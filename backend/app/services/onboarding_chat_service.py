"""Ask RepoMind: answers questions about an analysed repository with Claude,
grounded in what RepoMind extracted from the code.

For each question we retrieve the most relevant functions, classes and files
with the code-search index (names, paths, doc comments, code snippets), add
the repository's computed facts (purpose, entry points, most depended-on
files), and ask Claude to answer only from that context and to cite files.
Without an API key the service reports that it is not configured; it never
falls back to canned answers.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"
MAX_HISTORY_TURNS = 6
CONTEXT_RESULTS = 10

SYSTEM_PROMPT = """You are RepoMind's onboarding assistant. You help an engineer who is new to a code \
repository understand it.

Answer only from the repository context in the user's message: the retrieved code \
(functions, classes and files with their doc comments and code excerpts) and the \
repository facts. When the context does not contain the answer, say so plainly and \
suggest what to search for or which file to open; do not fill gaps from general \
knowledge about similarly named projects.

Cite the code you rely on as `path/to/file.ext:line` (use the paths and line numbers \
given in the context). Keep answers short: lead with the direct answer, then the \
supporting files. Use Markdown with backticks for code names."""


def api_configured() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


class OnboardingChatService:
    def __init__(self, neo4j_client, anthropic_client=None):
        self._neo4j = neo4j_client
        self._anthropic = anthropic_client

    # ── context ──────────────────────────────────────────────────────────

    def _retrieve(self, analysis_id: str, question: str) -> List[Dict[str, Any]]:
        from app.services.code_search_service import CodeSearchService
        res = CodeSearchService(self._neo4j).search(analysis_id, question, top_k=CONTEXT_RESULTS)
        return res.get("results", [])

    def _facts(self, analysis_id: str) -> Dict[str, Any]:
        from app.services.repository_architect import RepositoryArchitectService
        try:
            return RepositoryArchitectService(client=self._neo4j).analyze_repository(analysis_id) or {}
        except Exception as exc:  # facts are helpful, not required
            logger.warning("onboarding chat: summary unavailable (%s)", exc)
            return {}

    @staticmethod
    def _format_context(repo_name: str, facts: Dict[str, Any], hits: List[Dict[str, Any]],
                        snippets: Dict[str, str]) -> str:
        lines = [f"# Repository: {repo_name}"]
        ri = facts.get("repositoryIntelligence") or {}
        purpose = (ri.get("projectPurpose") or {}).get("description")
        if purpose:
            lines.append(f"Purpose (from its README/manifest): {purpose}")
        domain = (ri.get("domain") or {}).get("domain")
        if domain:
            lines.append(f"Kind of project: {domain}")
        if facts.get("totalFiles"):
            lines.append(f"Size: {facts['totalFiles']} source files, {facts.get('totalFunctions', 0)} functions, "
                         f"{facts.get('totalClasses', 0)} classes.")
        start = ri.get("startHere") or []
        if start:
            lines.append("Suggested reading order: " + "; ".join(
                f"{s.get('path')} ({(s.get('reason') or '')[:120]})" for s in start[:5]))
        flow = ri.get("executionFlow") or []
        if flow:
            lines.append("Call path: " + " → ".join(step.get("step", "") for step in flow[:6]))
        crit = facts.get("mostDependedOnFiles") or []
        if crit:
            lines.append("Most depended-on files: " + ", ".join(
                f"{c.get('path')} ({c.get('dependencyCount')} dependents)" for c in crit[:5]))
        integrations = [i.get("title") for i in (ri.get("integrations") or []) if i.get("title")]
        if integrations:
            lines.append("External dependencies: " + ", ".join(integrations[:8]))

        lines.append("")
        lines.append("# Retrieved code (most relevant first)")
        for i, h in enumerate(hits, 1):
            loc = h.get("filePath", "")
            if h.get("lineStart"):
                loc += f":{h['lineStart']}"
            lines.append(f"## [{i}] {h.get('type')} `{h.get('name')}` — {loc}")
            if h.get("snippet"):
                lines.append(f"Doc/summary: {h['snippet']}")
            code = snippets.get(h.get("id", ""))
            if code:
                lines.append("```\n" + code[:600] + "\n```")
        return "\n".join(lines)

    def _code_snippets(self, analysis_id: str, ids: List[str]) -> Dict[str, str]:
        if not ids:
            return {}
        rows = self._neo4j.run_query(
            """
            UNWIND $ids AS nid
            MATCH (n:Function {id: nid}) RETURN n.id AS id, coalesce(n.body_snippet, '') AS code
            UNION ALL
            UNWIND $ids AS nid
            MATCH (n:Class {id: nid}) RETURN n.id AS id, coalesce(n.docstring, '') AS code
            """,
            {"ids": ids},
        )
        return {r["id"]: r["code"] for r in rows if r.get("code")}

    # ── answer ───────────────────────────────────────────────────────────

    def answer(self, analysis_id: str, repo_name: str, question: str,
               history: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
        hits = self._retrieve(analysis_id, question)
        facts = self._facts(analysis_id)
        snippets = self._code_snippets(analysis_id, [h["id"] for h in hits if h.get("type") in ("function", "class")])
        context = self._format_context(repo_name, facts, hits, snippets)

        messages: List[Dict[str, Any]] = []
        for turn in (history or [])[-MAX_HISTORY_TURNS * 2:]:
            role = turn.get("role")
            text = (turn.get("content") or "").strip()
            if role in ("user", "assistant") and text:
                if messages and messages[-1]["role"] == role:
                    messages[-1]["content"] += "\n\n" + text
                else:
                    messages.append({"role": role, "content": text})
        while messages and messages[0]["role"] != "user":
            messages.pop(0)
        messages.append({"role": "user", "content": f"{context}\n\n# Question\n{question}"})

        response = self._anthropic.beta.messages.create(
            model=MODEL,
            max_tokens=4000,
            system=SYSTEM_PROMPT,
            messages=messages,
            output_config={"effort": "medium"},
            # On a policy decline the API retries on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            return {"answer": "I can't help with that question. Try asking about how this repository's code works.",
                    "sources": [], "model": response.model, "refused": True}

        text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text").strip()
        known = {h.get("filePath") for h in hits if h.get("filePath")}
        cited = _cited_paths(text)
        sources = []
        for h in hits:
            fp = h.get("filePath")
            if fp in cited and fp not in [s["file"] for s in sources]:
                sources.append({"file": fp, "line": h.get("lineStart"), "name": h.get("name")})
        return {
            "answer": text,
            "sources": sources,
            # Paths the answer mentions that were not in the retrieved context
            "unverifiedPaths": sorted(p for p in cited if p not in known),
            "retrieved": [{"file": h.get("filePath"), "line": h.get("lineStart"), "name": h.get("name")} for h in hits],
            "model": response.model,
            "refused": False,
        }


_PATH_RE = re.compile(
    r"(?<![\w/.-])([\w./@-]+\.(?:py|pyi|js|jsx|mjs|cjs|ts|tsx|java|kt|kts|go|rs|rb|php|cs|c|h|cc|cpp|hpp|"
    r"swift|scala|md|json|toml|ya?ml|cfg|ini|gradle|xml|html|css))(?![\w])")


def _cited_paths(text: str) -> set:
    """File paths an answer mentions (`src/app.py`, `app.py:12`)."""
    return {m.group(1) for m in _PATH_RE.finditer(text or "")}
