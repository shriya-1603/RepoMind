"""Resolve import statements to files inside the analyzed repository.

One resolver per analysis. It knows every parsed file (repository-relative
paths) and maps an import, as recorded by the language parsers, to the file it
refers to, or to nothing when the import points outside the repository
(standard library, npm/PyPI/Maven packages).

Supported:
  * Python      relative (``from .x import y``), absolute dotted modules
                (``a.b.c`` → a/b/c.py or a/b/c/__init__.py, also under src/,
                lib/…), and script-style sibling imports (``import helpers``
                next to helpers.py).
  * JS / TS     relative specifiers (``./x``, ``../x``) with extension and
                ``index`` resolution, including the TS ESM convention of
                importing ``./x.js`` for ``x.ts``; repo-root style specifiers
                (``src/x``).
  * Java        fully-qualified class imports (``com.a.B``) via the package
                path under ``src/main/java`` (or any ``java``/``src`` root);
                static member imports fall back to their class.

Deliberately NOT done: matching a bare name (``typing``, ``utils``) against
any file with that basename anywhere in the repo, which produced false links
such as ``import typing`` → ``src/flask/typing.py``.
"""

from __future__ import annotations

import posixpath
from typing import Any, Dict, Iterable, List, Optional

# Imports of a whole package/namespace (Go, C#) link to at most this many files
MAX_PACKAGE_FANOUT = 40

PY_EXTS = (".py",)
JS_EXTS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
JS_RUNTIME_EXTS = (".js", ".jsx", ".mjs", ".cjs")
JAVA_EXTS = (".java",)

# Folders that hold importable code but are not part of the module name.
_PY_SOURCE_ROOTS = ("src", "lib", "python", "source")
_JAVA_SOURCE_MARKERS = ("java", "java-templates", "kotlin", "src")


_OTHER_LANG_EXTS = {
    ".go": "go", ".rs": "rust", ".cs": "csharp", ".rb": "ruby", ".php": "php",
    ".kt": "kotlin", ".kts": "kotlin", ".c": "c", ".h": "c", ".cc": "c", ".cpp": "c",
    ".cxx": "c", ".hpp": "c", ".hh": "c", ".hxx": "c",
}


def _lang_of(path: str) -> str:
    p = path.lower()
    if p.endswith(PY_EXTS):
        return "python"
    if p.endswith(JS_EXTS):
        return "js"
    if p.endswith(JAVA_EXTS):
        return "java"
    return _OTHER_LANG_EXTS.get(posixpath.splitext(p)[1], "other")


class ImportResolver:
    def __init__(self, rel_paths: Iterable[str], file_meta: Optional[Dict[str, Dict[str, Any]]] = None,
                 project: Optional[Dict[str, Any]] = None):
        self.paths = set(p.replace("\\", "/") for p in rel_paths if p)
        self.meta = file_meta or {}
        self.project = project or {}
        self._by_dir: Dict[str, List[str]] = {}
        for p in sorted(self.paths):
            self._by_dir.setdefault(posixpath.dirname(p), []).append(p)
        # package / namespace → files (C#, Kotlin, PHP declare it in the file)
        self._by_package: Dict[str, List[str]] = {}
        for p in sorted(self.paths):
            pkg = (self.meta.get(p) or {}).get("package") or ""
            if pkg:
                self._by_package.setdefault(pkg, []).append(p)
        # basename → files (C/C++ includes, Ruby requires, PHP class files)
        self._by_basename: Dict[str, List[str]] = {}
        for p in sorted(self.paths):
            self._by_basename.setdefault(posixpath.basename(p), []).append(p)

        # Python: dotted module name → file
        self.py_modules: Dict[str, str] = {}
        # Java: fully-qualified class name → file
        self.java_classes: Dict[str, str] = {}

        for path in sorted(self.paths):  # sorted → deterministic on collisions
            lang = _lang_of(path)
            if lang == "python":
                self._register_python(path)
            elif lang == "java":
                self._register_java(path)

    # ── registration ────────────────────────────────────────────────────────

    def _register_python(self, path: str) -> None:
        parts = path[: -len(".py")].split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if not parts:
            return
        keys = [".".join(parts)]
        if len(parts) > 1 and parts[0] in _PY_SOURCE_ROOTS:
            keys.append(".".join(parts[1:]))
        for key in keys:
            self.py_modules.setdefault(key, path)

    def _register_java(self, path: str) -> None:
        parts = path[: -len(".java")].split("/")
        # Use the segment after the last source marker (src/main/java/com/x/Y → com.x.Y)
        start = 0
        for i, seg in enumerate(parts[:-1]):
            if seg in _JAVA_SOURCE_MARKERS:
                start = i + 1
        fqn = ".".join(parts[start:])
        if fqn:
            self.java_classes.setdefault(fqn, path)

    # ── resolution ──────────────────────────────────────────────────────────

    def resolve(self, importer: str, module: str, names: Optional[List[str]] = None,
                aliases: Optional[Dict[str, str]] = None) -> List[str]:
        """Repository files an import refers to (usually 0 or 1).

        `names` are the local names an import binds; `aliases` maps a local
        alias back to the imported name (`from . import typing as ft`).
        """
        importer = (importer or "").replace("\\", "/")
        if not module:
            return []
        lang = _lang_of(importer)
        if lang == "python":
            aliases = aliases or {}
            hit = self._resolve_python(importer, module)
            # `from pkg import submodule` depends on pkg/submodule.py
            sep = "" if module.endswith(".") else "."
            submodules: List[str] = []
            non_submodule_names = 0
            for name in names or []:
                orig = aliases.get(name, name)
                if not orig or orig == "*" or not orig.isidentifier():
                    non_submodule_names += 1
                    continue
                sub = self._resolve_python(importer, f"{module}{sep}{orig}")
                is_submodule = bool(sub) and (
                    sub == f"{orig}.py" or sub.endswith(f"/{orig}.py") or sub.endswith(f"/{orig}/__init__.py")
                ) and sub != hit
                if is_submodule:
                    if sub not in submodules:
                        submodules.append(sub)
                else:
                    non_submodule_names += 1
            hits: List[str] = []
            # The package itself only counts when something is taken from it
            # (`from . import cli` is a dependency on cli.py, not on __init__.py).
            if hit and (non_submodule_names or not submodules):
                hits.append(hit)
            hits.extend(s for s in submodules if s not in hits)
            return hits
        if lang == "js":
            hit = self._resolve_js(importer, module)
            return [hit] if hit else []
        if lang == "java":
            return self._resolve_java(module, names or [])
        if lang == "go":
            return self._resolve_go(module)
        if lang == "rust":
            return self._resolve_rust(importer, module)
        if lang == "csharp":
            return self._by_package.get(module, [])[:MAX_PACKAGE_FANOUT]
        if lang == "kotlin":
            return self._resolve_kotlin(module, names or [])
        if lang == "php":
            return self._resolve_php(importer, module)
        if lang == "ruby":
            hit = self._resolve_ruby(importer, module)
            return [hit] if hit else []
        if lang == "c":
            hit = self._resolve_include(importer, module)
            return [hit] if hit else []
        return []

    # ── JS/TS aliases and workspace packages ────────────────────────────────

    def _resolve_js_bare(self, importer: str, spec: str) -> Optional[str]:
        # npm / yarn / pnpm workspace package imported by name (or name/subpath)
        for name, pkg in sorted((self.project.get("js_packages") or {}).items(), key=lambda kv: -len(kv[0])):
            if spec == name or spec.startswith(name + "/"):
                sub = spec[len(name):].lstrip("/")
                base_dir = pkg.get("dir", "")
                if sub:
                    hit = self._js_candidates(posixpath.normpath(posixpath.join(base_dir, sub))) or \
                          self._js_candidates(posixpath.normpath(posixpath.join(base_dir, "src", sub)))
                    if hit:
                        return hit
                for entry in pkg.get("entries", []):
                    hit = self._js_candidates(posixpath.normpath(posixpath.join(base_dir, entry)))
                    if hit:
                        return hit
        # tsconfig / jsconfig "paths" and "baseUrl" (nearest config above the importer)
        for cfg in self.project.get("ts_configs") or []:
            cdir = cfg.get("dir", "")
            if cdir and not (importer == cdir or importer.startswith(cdir + "/")):
                continue
            base = posixpath.normpath(posixpath.join(cdir, cfg.get("baseUrl") or "."))
            for pattern, targets in (cfg.get("paths") or {}).items():
                if "*" in pattern:
                    pre, _, post = pattern.partition("*")
                    if spec.startswith(pre) and spec.endswith(post) and len(spec) >= len(pre) + len(post):
                        star = spec[len(pre): len(spec) - len(post) if post else None]
                        for tgt in targets:
                            hit = self._js_candidates(posixpath.normpath(posixpath.join(base, tgt.replace("*", star))))
                            if hit:
                                return hit
                elif spec == pattern:
                    for tgt in targets:
                        hit = self._js_candidates(posixpath.normpath(posixpath.join(base, tgt)))
                        if hit:
                            return hit
            if cfg.get("baseUrl"):
                hit = self._js_candidates(posixpath.normpath(posixpath.join(base, spec)))
                if hit:
                    return hit
        return None

    # ── Go ──────────────────────────────────────────────────────────────────

    def _resolve_go(self, import_path: str) -> List[str]:
        for mod, mod_dir in sorted(self.project.get("go_modules") or [], key=lambda m: -len(m[0])):
            if import_path == mod or import_path.startswith(mod + "/"):
                rel = import_path[len(mod):].lstrip("/")
                pkg_dir = posixpath.normpath(posixpath.join(mod_dir, rel)) if (mod_dir or rel) else ""
                pkg_dir = "" if pkg_dir == "." else pkg_dir
                files = [p for p in self._by_dir.get(pkg_dir, []) if p.endswith(".go") and not p.endswith("_test.go")]
                return files[:MAX_PACKAGE_FANOUT]
        return []

    # ── Rust ────────────────────────────────────────────────────────────────

    def _resolve_rust(self, importer: str, path: str) -> List[str]:
        d = posixpath.dirname(importer)
        if path and "::" not in path and not path.startswith(("crate", "self", "super")):
            # `mod name;` → sibling file (or <current module>/name.rs in Rust 2018)
            stem = posixpath.splitext(posixpath.basename(importer))[0]
            bases = [d] if stem in ("mod", "lib", "main") else [posixpath.join(d, stem), d]
            for b in bases:
                for cand in (posixpath.join(b, path + ".rs"), posixpath.join(b, path, "mod.rs")):
                    cand = posixpath.normpath(cand)
                    if cand in self.paths:
                        return [cand]
            return []
        segs = path.split("::")
        if segs[0] == "crate":
            parts = importer.split("/")
            root = "/".join(parts[: parts.index("src") + 1]) if "src" in parts else d
            base_segs = root.split("/") if root else []
            segs = segs[1:]
        elif segs[0] in ("self", "super"):
            base_segs = d.split("/") if d else []
            while segs and segs[0] == "super":
                base_segs = base_segs[:-1]
                segs = segs[1:]
            if segs and segs[0] == "self":
                segs = segs[1:]
        else:
            return []  # external crate
        for n in range(len(segs), 0, -1):  # the tail may be an item, not a module
            stem = "/".join(base_segs + segs[:n])
            for cand in (stem + ".rs", stem + "/mod.rs"):
                if cand in self.paths:
                    return [cand]
        return []

    # ── Kotlin / PHP / Ruby / C ─────────────────────────────────────────────

    def _resolve_kotlin(self, package: str, names: List[str]) -> List[str]:
        files = self._by_package.get(package, [])
        hits = [f for f in files for n in names if posixpath.splitext(posixpath.basename(f))[0] == n]
        if not hits:
            # A top-level function or a class defined in a differently named file
            hits = files[:3]
        return hits

    def _resolve_php(self, importer: str, module: str) -> List[str]:
        if module.endswith(".php") or "/" in module:
            for base in (posixpath.dirname(importer), ""):
                cand = posixpath.normpath(posixpath.join(base, module.lstrip("/")))
                if cand in self.paths:
                    return [cand]
            return []
        ns = module.replace("\\", "/").strip("/")
        for prefix, pdir in sorted(self.project.get("psr4") or [], key=lambda m: -len(m[0])):
            pre = prefix.replace("\\", "/").strip("/")
            if ns == pre or ns.startswith(pre + "/"):
                cand = posixpath.normpath(posixpath.join(pdir, ns[len(pre):].lstrip("/") + ".php"))
                if cand in self.paths:
                    return [cand]
        tail = ns.split("/")
        for n in range(len(tail), 0, -1):
            suffix = "/".join(tail[-n:]) + ".php"
            hits = [p for p in self._by_basename.get(tail[-1] + ".php", []) if p.endswith(suffix)]
            if len(hits) == 1:
                return hits
        return []

    def _resolve_ruby(self, importer: str, module: str) -> Optional[str]:
        name = module if module.endswith(".rb") else module + ".rb"
        for base in (posixpath.dirname(importer), "lib", ""):
            cand = posixpath.normpath(posixpath.join(base, name))
            if cand in self.paths:
                return cand
        hits = [p for p in self._by_basename.get(posixpath.basename(name), []) if p.endswith("/" + name) or p == name]
        return hits[0] if len(hits) == 1 else None

    def _resolve_include(self, importer: str, header: str) -> Optional[str]:
        cand = posixpath.normpath(posixpath.join(posixpath.dirname(importer), header))
        if cand in self.paths:
            return cand
        hits = [p for p in self._by_basename.get(posixpath.basename(header), []) if p == header or p.endswith("/" + header)]
        return hits[0] if hits else None

    def _resolve_python(self, importer: str, module: str) -> Optional[str]:
        importer_dir = posixpath.dirname(importer)
        if module.startswith("."):
            dots = len(module) - len(module.lstrip("."))
            rest = module.lstrip(".")
            base = importer_dir.split("/") if importer_dir else []
            if dots > 1:
                if len(base) < dots - 1:
                    return None
                base = base[: len(base) - (dots - 1)]
            parts = base + (rest.split(".") if rest else [])
            return self._python_path(parts)

        hit = self.py_modules.get(module)
        if hit:
            return hit
        # Script-style import of a sibling module: only a plain script folder is
        # on sys.path. Inside a package, Python 3 imports are absolute, so
        # `import typing` in flask/app.py is the standard library, not flask/typing.py.
        if self._is_package_dir(importer_dir):
            return None
        parts = (importer_dir.split("/") if importer_dir else []) + module.split(".")
        return self._python_path(parts)

    def _is_package_dir(self, directory: str) -> bool:
        return (f"{directory}/__init__.py" if directory else "__init__.py") in self.paths

    def _python_path(self, parts: List[str]) -> Optional[str]:
        if not parts:
            return None
        stem = "/".join(parts)
        for cand in (stem + ".py", stem + "/__init__.py"):
            if cand in self.paths:
                return cand
        return None

    def _resolve_js(self, importer: str, spec: str) -> Optional[str]:
        spec = spec.split("?")[0].split("#")[0]
        if spec.startswith((".", "/")):
            base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), spec))
        else:
            # Bare specifier: a workspace package or tsconfig alias, else an npm
            # package unless it names a repo path
            hit = self._resolve_js_bare(importer, spec)
            if hit:
                return hit
            base = posixpath.normpath(spec)
        if base.startswith(".."):
            return None
        return self._js_candidates(base)

    def _js_candidates(self, base: str) -> Optional[str]:
        if base in self.paths:
            return base
        stems = [base]
        lower = base.lower()
        for ext in JS_RUNTIME_EXTS:
            if lower.endswith(ext):
                stems.append(base[: -len(ext)])  # ./x.js → x.ts (TS ESM convention)
                break
        for stem in stems:
            for ext in JS_EXTS:
                if stem + ext in self.paths:
                    return stem + ext
            for ext in JS_EXTS:
                cand = stem + "/index" + ext
                if cand in self.paths:
                    return cand
        return None

    def _resolve_java(self, package: str, names: List[str]) -> List[str]:
        hits: List[str] = []
        for name in names or []:
            if name == "*":
                continue
            fqn = f"{package}.{name}" if package else name
            hit = self.java_classes.get(fqn)
            if not hit:
                # static import com.x.Y.member → class com.x.Y
                hit = self.java_classes.get(package)
            if hit and hit not in hits:
                hits.append(hit)
        return hits
