"""Parser service for scanning multi-language repositories.

Supports: Python (.py), JavaScript (.js, .jsx), TypeScript (.ts, .tsx), Java (.java).
All parsers share the same output schema so the rest of the stack (graph_service,
neo4j, semantic search, impact analysis, change simulation) requires zero modification.
"""

import json
import logging
import os
import re
from pathlib import Path
from typing import Callable, Dict, List, Any, Optional

from app.parsers.python_parser import PythonParser
from app.parsers.java_parser import JavaParser
from app.parsers.jsts_parser import JSTSParser
from app.parsers.multi_lang_parser import MultiLangParser

logger = logging.getLogger(__name__)

# ── Language detection ────────────────────────────────────────────────────────

# Map file extension → (language tag, parser key)
_EXT_MAP: Dict[str, str] = {
    ".py":   "python",
    ".java": "java",
    ".js":   "javascript",
    ".jsx":  "javascript",
    ".mjs":  "javascript",
    ".cjs":  "javascript",
    ".ts":   "typescript",
    ".mts":  "typescript",
    ".cts":  "typescript",
    ".tsx":  "tsx",
    # Handled by MultiLangParser (tree-sitter grammars per language)
    ".go":   "go",
    ".rs":   "rust",
    ".cs":   "csharp",
    ".rb":   "ruby",
    ".php":  "php",
    ".kt":   "kotlin",
    ".kts":  "kotlin",
    ".c":    "c",
    ".h":    "cpp",
    ".cc":   "cpp",
    ".cpp":  "cpp",
    ".cxx":  "cpp",
    ".hpp":  "cpp",
    ".hh":   "cpp",
    ".hxx":  "cpp",
}

# Code files we cannot parse yet; counted so the dashboard can say so.
_OTHER_CODE_EXTS = {".swift", ".scala", ".dart", ".lua", ".ex", ".exs", ".erl", ".hs", ".ml", ".fs",
                    ".m", ".mm", ".vue", ".svelte", ".r", ".jl", ".clj", ".groovy", ".pl", ".sh", ".zig"}

_MULTI_LANGS = {"go", "rust", "csharp", "ruby", "php", "kotlin", "c", "cpp"}

# ── File selection ───────────────────────────────────────────────────────────

DEFAULT_MAX_FILES = 0  # 0 = analyze every file

# Folder names whose contents are tests, docs or sites rather than product code.
_TEST_DIRS = {"test", "tests", "__tests__", "__test__", "spec", "specs", "e2e",
              "testing", "testdata", "test_data", "fixtures", "__fixtures__",
              "__mocks__", "mocks", "benchmark", "benchmarks", "bench"}
_DOC_DIRS = {"docs", "doc", "documentation", "website", "site", "www",
             "examples", "example", "samples", "sample", "demo", "demos",
             "storybook", ".storybook", "stories"}
# Folder names that usually hold the core product code.
_SOURCE_ROOTS = {"src", "lib", "app", "source", "pkg", "internal", "cmd", "core", "packages"}


def classify_path(rel_path: str) -> str:
    """Return 'test', 'docs' or 'source' for a repository-relative file path."""
    parts = rel_path.lower().split("/")
    dirs, name = parts[:-1], parts[-1]
    if any(d in _TEST_DIRS for d in dirs):
        return "test"
    stem = name.rsplit(".", 1)[0]
    if (
        name.startswith("test_") or stem.endswith("_test")
        or ".test." in name or ".spec." in name
        or name in ("conftest.py",)
        or (name.endswith((".java", ".cs", ".kt", ".php")) and (stem.endswith("test") or stem.endswith("tests")))
        or (name.endswith(".rb") and stem.endswith("_spec"))
    ):
        return "test"
    if any(d in _DOC_DIRS for d in dirs):
        return "docs"
    if name.startswith(("vitest.", "jest.", "karma.", "playwright.", "cypress.")) or "benchmark" in name:
        return "test"
    return "source"


def _priority_key(rel_path: str):
    """Sort key: core source folders first, then shallower files, then path."""
    parts = rel_path.split("/")
    dirs = [d.lower() for d in parts[:-1]]
    if dirs and dirs[0] in _SOURCE_ROOTS or "src" in dirs:
        bucket = 0
    elif not dirs:
        bucket = 1  # root-level files: entry points, setup scripts
    else:
        bucket = 2
    return (bucket, len(parts), rel_path)


# Project / build files read during the scan (all of them, so monorepos with
# manifests in sub-folders are understood too)
_PROJECT_FILES = {
    "package.json", "tsconfig.json", "jsconfig.json", "tsconfig.base.json", "go.mod", "composer.json",
    "pyproject.toml", "requirements.txt", "setup.py", "pom.xml", "build.gradle", "build.gradle.kts",
    "Cargo.toml", "Gemfile",
}
_MAX_MANIFESTS = 60


def _loose_json(text: str) -> Any:
    """JSON with comments and trailing commas (tsconfig style)."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r'(?m)(^|[^:"\\])//.*$', r"\1", text)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    return json.loads(text)


def _collect_project_file(path: str, repo_path: str, project: Dict[str, Any]) -> None:
    rel = os.path.relpath(path, repo_path).replace("\\", "/")
    rel_dir = os.path.dirname(rel)
    if classify_path(rel) != "source":
        return  # examples / tests / docs manifests do not describe the project
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            text = fh.read(400_000)
    except OSError:
        return
    name = os.path.basename(path)
    try:
        if name == "go.mod":
            m = re.search(r"^module\s+(\S+)", text, re.M)
            if m:
                project["go_modules"].append((m.group(1), rel_dir))
        elif name in ("tsconfig.json", "jsconfig.json", "tsconfig.base.json"):
            cfg = _loose_json(text)
            opts = cfg.get("compilerOptions") or {}
            if opts.get("paths") or opts.get("baseUrl"):
                project["ts_configs"].append({"dir": rel_dir, "baseUrl": opts.get("baseUrl"), "paths": opts.get("paths") or {}})
        elif name == "package.json":
            pkg = json.loads(text)
            entries = []
            for key in ("source", "module", "main", "types"):
                if isinstance(pkg.get(key), str):
                    entries.append(pkg[key])
            exp = pkg.get("exports")
            if isinstance(exp, str):
                entries.append(exp)
            elif isinstance(exp, dict) and isinstance(exp.get("."), (str, dict)):
                dot = exp["."]
                entries.extend(v for v in ([dot] if isinstance(dot, str) else dot.values()) if isinstance(v, str))
            entries += ["src/index", "index"]
            if pkg.get("name"):
                project["js_packages"][pkg["name"]] = {"dir": rel_dir, "entries": entries}
            keep = ("name", "description", "dependencies", "peerDependencies", "devDependencies", "bin", "keywords", "main", "workspaces")
            text = json.dumps({k: pkg[k] for k in keep if k in pkg})
        elif name == "composer.json":
            comp = json.loads(text)
            for prefix, dirs in ((comp.get("autoload") or {}).get("psr-4") or {}).items():
                for d in (dirs if isinstance(dirs, list) else [dirs]):
                    project["psr4"].append((prefix, os.path.normpath(os.path.join(rel_dir, d)).replace("\\", "/")))
    except Exception:
        pass
    if name not in ("tsconfig.json", "jsconfig.json", "tsconfig.base.json") and len(project["manifests"]) < _MAX_MANIFESTS:
        project["manifests"][rel] = text[:40000]


def _count_lines(path: str) -> int:
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    except OSError:
        return 0


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


def _max_files_setting() -> int:
    try:
        return max(0, int(os.getenv("REPOMIND_MAX_FILES", DEFAULT_MAX_FILES)))
    except ValueError:
        return DEFAULT_MAX_FILES

# Directories to always skip
_SKIP_DIRS = {
    # Python
    "__pycache__", ".pytest_cache", ".tox", ".mypy_cache",
    # JS/TS
    "node_modules", "dist", "build", ".next", ".nuxt", "coverage",
    # Java
    "target", ".gradle", ".mvn",
    # VCS / IDE
    ".git", ".idea", ".vscode",
    # Venvs
    ".venv", "venv", "env",
    # Large or temporary directories
    "vendor", "tmp",
}

# File name patterns to skip (exact match)
_SKIP_FILES = {
    # Minified
    ".min.js", ".min.ts",
    # Auto-generated TS
    ".d.ts",
}


class ParserService:
    """Service for parsing multi-language repositories into a unified schema."""

    def __init__(self):
        # Lazily initialized parsers
        self._parsers: Dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Parser factory (lazy init)
    # ------------------------------------------------------------------

    def _get_parser(self, lang: str):
        if lang not in self._parsers:
            if lang == "python":
                self._parsers["python"] = PythonParser()
            elif lang == "java":
                self._parsers["java"] = JavaParser()
            elif lang == "javascript":
                self._parsers["javascript"] = JSTSParser(language="javascript")
            elif lang == "typescript":
                self._parsers["typescript"] = JSTSParser(language="typescript")
            elif lang == "tsx":
                self._parsers["tsx"] = JSTSParser(language="tsx")
            elif lang in _MULTI_LANGS:
                try:
                    self._parsers[lang] = MultiLangParser(lang)
                except Exception as exc:  # grammar not installed
                    logger.warning("No parser for %s: %s", lang, exc)
                    return None
            else:
                return None
        return self._parsers[lang]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def scan_repository(
        self,
        repo_path: str,
        max_files: Optional[int] = None,
        include_tests_and_docs: Optional[bool] = None,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> Dict[str, Any]:
        """
        Scan a repository and extract code structure across all supported languages.

        File selection: every supported file is analyzed and tagged source / test /
        docs. Set ``include_tests_and_docs=False`` (or env
        REPOMIND_SKIP_TESTS_AND_DOCS=1) to leave tests and docs out. An optional
        ``max_files`` cap (env REPOMIND_MAX_FILES, default 0 = no limit) parses
        core source folders first. ``progress(done, total)`` is called while
        parsing. ``result["coverage"]`` reports found / analyzed counts.

        Output schema is identical to the original Python-only version so
        graph_service, neo4j, semantic search, impact analysis, change simulation,
        and repository architect all continue to work without modification.

        Returns:
            {
              "repository": str,
              "files": [...],
              "functions": [...],
              "classes": [...],
              "imports": [...],
              "calls": [...],
              "inheritance": [...],
              "errors": [...],
              "file_count": int,
              "parsed_count": int,
              "summary": {...},
              "languages": {...},   # language → file count (bonus info)
            }
        """
        if not os.path.isdir(repo_path):
            return {"error": f"Repository path not found: {repo_path}"}

        result: Dict[str, Any] = {
            "repository": repo_path,
            "files": [],
            "functions": [],
            "classes": [],
            "imports": [],
            "calls": [],
            "inheritance": [],
            "errors": [],
            "file_count": 0,
            "parsed_count": 0,
            "languages": {},
        }

        limit = max_files if max_files is not None else _max_files_setting()
        include_non_source = (
            include_tests_and_docs if include_tests_and_docs is not None
            else not _env_flag("REPOMIND_SKIP_TESTS_AND_DOCS")
        )

        # Pass 1: find every supported source file, without parsing anything.
        files_scanned = 0
        unsupported: Dict[str, int] = {}
        project: Dict[str, Any] = {"go_modules": [], "ts_configs": [], "js_packages": {}, "psr4": [], "manifests": {}}
        candidates: List[Dict[str, Any]] = []
        for root, dirs, files in os.walk(repo_path):
            # Filter directories in-place to prune the walk
            dirs[:] = [
                d for d in dirs
                if not d.startswith(".")
                and d not in _SKIP_DIRS
                and not d.endswith("egg-info")
            ]

            for filename in files:
                files_scanned += 1
                if filename in _PROJECT_FILES or filename.endswith(".csproj"):
                    _collect_project_file(os.path.join(root, filename), repo_path, project)
                ext = Path(filename).suffix.lower()
                lang = _EXT_MAP.get(ext)
                if not lang:
                    if ext in _OTHER_CODE_EXTS:
                        unsupported[ext] = unsupported.get(ext, 0) + 1
                    continue  # unsupported extension

                # Skip patterns like *.min.js, *.d.ts
                if any(filename.endswith(skip) for skip in _SKIP_FILES):
                    continue

                file_path = os.path.join(root, filename)
                rel = os.path.relpath(file_path, repo_path).replace("\\", "/")
                candidates.append({
                    "abs": file_path,
                    "rel": rel,
                    "lang": lang,
                    "category": classify_path(rel),
                })

        # Pass 2: every file is analyzed by default. Each keeps its category
        # (source / test / docs) so views can separate product code from tests.
        # If a limit is configured, core source folders (src/, lib/, app/…)
        # are parsed first and tests/docs last.
        excluded = [c for c in candidates if c["category"] != "source"]
        selectable = candidates if include_non_source else [c for c in candidates if c["category"] == "source"]
        selectable.sort(key=lambda c: (c["category"] != "source", _priority_key(c["rel"])))
        selected = selectable[:limit] if limit > 0 else selectable
        over_limit = len(selectable) - len(selected)

        files_parsed = 0
        total_selected = len(selected)
        for idx, cand in enumerate(selected):
            if progress and (idx % 250 == 0):
                progress(idx, total_selected)
            lang = cand["lang"]
            result["file_count"] += 1
            result["languages"][lang] = result["languages"].get(lang, 0) + 1

            parser = self._get_parser(lang)
            if parser is None:
                result["errors"].append({"file": cand["abs"], "error": f"No parser for lang={lang}"})
                continue

            self._parse_and_merge(parser, cand["abs"], repo_path, result, cand["category"])
            files_parsed += 1
        if progress:
            progress(total_selected, total_selected)

        files_skipped = over_limit + (0 if include_non_source else len(excluded))
        # Nearest tsconfig first when several apply (deepest directory wins)
        project["ts_configs"].sort(key=lambda c: -len(c.get("dir", "")))
        result["project_config"] = {k: v for k, v in project.items() if k != "manifests"}
        result["manifests"] = project["manifests"]
        analyzed_by_cat: Dict[str, int] = {"source": 0, "test": 0, "docs": 0}
        for f in result["files"]:
            analyzed_by_cat[f.get("category", "source")] = analyzed_by_cat.get(f.get("category", "source"), 0) + 1
        result["coverage"] = {
            "totalFilesFound": len(candidates),
            "sourceFilesFound": len(candidates) - len(excluded),
            "filesAnalyzed": result["parsed_count"],
            "sourceFilesAnalyzed": analyzed_by_cat.get("source", 0),
            "testFilesAnalyzed": analyzed_by_cat.get("test", 0),
            "docsFilesAnalyzed": analyzed_by_cat.get("docs", 0),
            "failedFiles": len(result["errors"]),
            "unsupportedCodeFiles": unsupported,
            "excludedTestsAndDocs": 0 if include_non_source else len(excluded),
            "skippedOverLimit": over_limit,
            "fileLimit": limit,
            "includeTestsAndDocs": include_non_source,
        }

        # Deduplicate imports by (type, module) per file, merging their names
        # (Java lists one class per import of the same package, so dropping
        # duplicates lost every class after the first).
        merged: Dict[tuple, Dict[str, Any]] = {}
        unique_imports = []
        for imp in result["imports"]:
            key = (imp.get("type"), imp.get("module"), imp.get("file"))
            if key not in merged:
                entry = {**imp, "names": list(imp.get("names") or [])}
                if imp.get("aliases"):
                    entry["aliases"] = dict(imp["aliases"])
                merged[key] = entry
                unique_imports.append(entry)
            else:
                names = merged[key]["names"]
                for n in imp.get("names") or []:
                    if n not in names:
                        names.append(n)
                if imp.get("aliases"):
                    merged[key].setdefault("aliases", {}).update(imp["aliases"])
                if imp.get("runtime", True):
                    merged[key]["runtime"] = True
        result["imports"] = unique_imports

        result["summary"] = {
            "total_files": result["file_count"],
            "parsed_files": result["parsed_count"],
            "failed_files": len(result["errors"]),
            "total_functions": len(result["functions"]),
            "total_classes": len(result["classes"]),
            "total_imports": len(result["imports"]),
            "total_calls": len(result["calls"]),
            "inheritance_relationships": len(result["inheritance"]),
            "languages": result["languages"],
            "files_scanned": files_scanned,
            "files_parsed": files_parsed,
            "files_skipped": files_skipped,
            "coverage": result["coverage"],
        }

        lang_str = ", ".join(f"{k}={v}" for k, v in result["languages"].items())
        logger.info(
            "ParserService.scan_repository: %d files parsed (%s), %d functions, "
            "%d classes, %d imports, %d errors",
            result["parsed_count"],
            lang_str,
            len(result["functions"]),
            len(result["classes"]),
            len(result["imports"]),
            len(result["errors"]),
        )

        return result

    # ------------------------------------------------------------------
    # Internal merge helper
    # ------------------------------------------------------------------

    def _parse_and_merge(
        self,
        parser,
        file_path: str,
        repo_path: str,
        result: Dict[str, Any],
        category: str = "source",
    ) -> None:
        """Parse one file and merge its output into the aggregated result."""
        try:
            file_result = parser.parse_file(file_path)
        except Exception as exc:
            result["errors"].append({"file": file_path, "error": str(exc)})
            return

        if "error" in file_result:
            result["errors"].append({"file": file_path, "error": file_result["error"]})
            return

        result["parsed_count"] += 1
        rel = os.path.relpath(file_path, repo_path).replace("\\", "/")

        result["files"].append({
            "path": rel,
            "rel_path": rel,
            "abs_path": file_path,
            "category": category,
            "language": _EXT_MAP.get(Path(file_path).suffix.lower(), ""),
            "package": file_result.get("package") or "",
            "var_types": file_result.get("var_types") or {},
            "lines_of_code": file_result.get("lines_of_code") or _count_lines(file_path),
            "functions_count": len(file_result.get("functions", [])),
            "classes_count": len(file_result.get("classes", [])),
            "imports_count": len(file_result.get("imports", [])),
        })

        for func in file_result.get("functions", []):
            result["functions"].append({**func, "file": rel, "rel_file": rel, "abs_file": file_path})

        for cls in file_result.get("classes", []):
            result["classes"].append({**cls, "file": rel, "rel_file": rel, "abs_file": file_path})

        for imp in file_result.get("imports", []):
            result["imports"].append({**imp, "file": rel, "rel_file": rel, "abs_file": file_path})

        for call in file_result.get("calls", []):
            result["calls"].append({**call, "file": rel, "rel_file": rel, "abs_file": file_path})

        for inh in file_result.get("inheritance", []):
            result["inheritance"].append({**inh, "file": rel, "rel_file": rel, "abs_file": file_path})
