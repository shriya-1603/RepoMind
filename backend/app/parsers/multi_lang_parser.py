"""Tree-sitter parser for Go, Rust, C#, Ruby, PHP, Kotlin, C and C++.

Produces the same per-file schema as the Python / JS-TS / Java parsers:
functions (name, line, end_line, params, classname), classes (name, line,
bases, methods), imports (type, module, names), calls (name, line, type,
receiver), inheritance, plus the file's package / namespace where the
language has one (used for import resolution).
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

import tree_sitter as ts


def _load(lang: str):
    if lang == "go":
        import tree_sitter_go as m; return m.language()
    if lang == "rust":
        import tree_sitter_rust as m; return m.language()
    if lang == "csharp":
        import tree_sitter_c_sharp as m; return m.language()
    if lang == "ruby":
        import tree_sitter_ruby as m; return m.language()
    if lang == "php":
        import tree_sitter_php as m; return m.language_php()
    if lang == "kotlin":
        import tree_sitter_kotlin as m; return m.language()
    if lang == "c":
        import tree_sitter_c as m; return m.language()
    if lang == "cpp":
        import tree_sitter_cpp as m; return m.language()
    raise ValueError(f"unsupported language {lang}")


def _t(node) -> str:
    return node.text.decode("utf-8", errors="ignore") if node is not None and node.text else ""


def _field(node, name):
    try:
        return node.child_by_field_name(name)
    except Exception:
        return None


def _first(node, *types):
    for c in node.children:
        if c.type in types:
            return c
    return None


# Node types per language ------------------------------------------------------

_FUNC_TYPES = {
    "go": {"function_declaration", "method_declaration"},
    "rust": {"function_item", "function_signature_item"},
    "csharp": {"method_declaration", "constructor_declaration", "local_function_statement"},
    "ruby": {"method", "singleton_method"},
    "php": {"function_definition", "method_declaration"},
    "kotlin": {"function_declaration"},
    "c": {"function_definition"},
    "cpp": {"function_definition"},
}
_CLASS_TYPES = {
    "go": {"type_spec"},
    "rust": {"struct_item", "enum_item", "trait_item", "union_item"},
    "csharp": {"class_declaration", "interface_declaration", "struct_declaration", "record_declaration", "enum_declaration"},
    "ruby": {"class", "module"},
    "php": {"class_declaration", "interface_declaration", "trait_declaration", "enum_declaration"},
    "kotlin": {"class_declaration", "object_declaration"},
    "c": {"struct_specifier", "enum_specifier", "union_specifier"},
    "cpp": {"class_specifier", "struct_specifier", "enum_specifier", "union_specifier"},
}
_CALL_TYPES = {
    "go": {"call_expression"},
    "rust": {"call_expression", "macro_invocation"},
    "csharp": {"invocation_expression"},
    "ruby": {"call"},
    "php": {"function_call_expression", "member_call_expression", "scoped_call_expression", "nullsafe_member_call_expression"},
    "kotlin": {"call_expression"},
    "c": {"call_expression"},
    "cpp": {"call_expression"},
}


class MultiLangParser:
    def __init__(self, language: str):
        self.lang = language
        self.parser = ts.Parser(ts.Language(_load(language)))

    # ── entry point ──────────────────────────────────────────────────────────
    def parse_file(self, file_path: str) -> Dict[str, Any]:
        try:
            with open(file_path, "rb") as fh:
                source = fh.read()
            tree = self.parser.parse(source)
        except Exception as exc:
            return {"error": f"Failed to parse {file_path}: {exc}", "file": file_path}
        root = tree.root_node
        out: Dict[str, Any] = {
            "file": file_path,
            "functions": [],
            "classes": [],
            "imports": [],
            "calls": [],
            "inheritance": [],
            "package": "",
            "lines_of_code": source.count(b"\n") + (1 if source and not source.endswith(b"\n") else 0),
        }
        self._walk(root, out, class_stack=[], fn_stack=[])
        return out

    # ── traversal ────────────────────────────────────────────────────────────
    def _walk(self, node, out, class_stack: List[str], fn_stack: List[str]):
        lang = self.lang
        t = node.type
        pushed_class = pushed_fn = False

        if t in _CLASS_TYPES[lang]:
            cls = self._class(node)
            if cls:
                out["classes"].append(cls)
                if cls.get("bases"):
                    out["inheritance"].append({"class": cls["name"], "inherits_from": cls["bases"]})
                class_stack.append(cls["name"]); pushed_class = True
        elif lang == "rust" and t == "impl_item":
            # methods inside `impl Type` belong to Type
            ty = _field(node, "type")
            trait = _field(node, "trait")
            name = _t(ty).split("<")[0] if ty is not None else ""
            if name:
                if trait is not None:
                    out["inheritance"].append({"class": name, "inherits_from": [_t(trait).split("<")[0]]})
                class_stack.append(name); pushed_class = True

        if t in _FUNC_TYPES[lang]:
            fn = self._function(node, class_stack)
            if fn:
                out["functions"].append(fn)
                fn_stack.append(fn["name"]); pushed_fn = True

        self._imports(node, out)

        if t in _CALL_TYPES[lang]:
            call = self._call(node)
            if call:
                out["calls"].append(call)

        if t in ("package_clause", "package_header", "namespace_declaration",
                 "file_scoped_namespace_declaration", "namespace_definition"):
            pkg = self._package(node)
            if pkg and not out["package"]:
                out["package"] = pkg

        for c in node.children:
            self._walk(c, out, class_stack, fn_stack)

        if pushed_class:
            class_stack.pop()
        if pushed_fn:
            fn_stack.pop()

    # ── pieces ───────────────────────────────────────────────────────────────
    def _function(self, node, class_stack) -> Optional[Dict[str, Any]]:
        lang = self.lang
        name = ""
        classname = class_stack[-1] if class_stack else ""
        if lang in ("c", "cpp"):
            decl = _field(node, "declarator")
            while decl is not None and decl.type not in ("function_declarator",):
                decl = _field(decl, "declarator")
            inner = _field(decl, "declarator") if decl is not None else None
            if inner is None:
                return None
            if inner.type == "qualified_identifier":
                scope = _field(inner, "scope")
                nm = _field(inner, "name")
                name = _t(nm)
                if scope is not None:
                    classname = _t(scope)
            else:
                name = _t(inner)
        elif lang == "go" and node.type == "method_declaration":
            name = _t(_field(node, "name"))
            recv = _field(node, "receiver")
            if recv is not None:
                classname = _t(recv).strip("()").split()[-1].lstrip("*").split("[")[0] if _t(recv).strip("()").split() else ""
        elif lang == "kotlin":
            nm = _field(node, "name") or _first(node, "simple_identifier", "identifier")
            name = _t(nm)
        else:
            name = _t(_field(node, "name"))
        if not name:
            return None
        return {
            "name": name.split("::")[-1],
            "line": node.start_point[0] + 1,
            "end_line": node.end_point[0] + 1,
            "params": [],
            "decorators": [],
            "classname": classname,
        }

    def _class(self, node) -> Optional[Dict[str, Any]]:
        lang = self.lang
        nm = _field(node, "name")
        if nm is None and lang == "kotlin":
            nm = _first(node, "type_identifier", "identifier", "simple_identifier")
        name = _t(nm)
        if lang in ("c", "cpp") and _field(node, "body") is None:
            return None  # forward declaration / type use, not a definition
        if not name:
            return None
        bases: List[str] = []
        if lang == "ruby":
            sc = _field(node, "superclass")
            if sc is not None:
                bases = [_t(sc).lstrip("<").strip()]
        elif lang == "csharp":
            bl = _first(node, "base_list")
            if bl is not None:
                bases = [_t(c).split("<")[0] for c in bl.children if c.is_named]
        elif lang == "php":
            bc = _first(node, "base_clause", "class_interface_clause")
            if bc is not None:
                bases = [_t(c) for c in bc.children if c.type in ("name", "qualified_name")]
        elif lang == "kotlin":
            ds = _first(node, "delegation_specifiers")
            if ds is not None:
                for spec in ds.children:
                    ut = spec
                    for c in spec.children:
                        if c.type in ("user_type", "constructor_invocation"):
                            ut = c
                    bases.append(_t(ut).split("(")[0].split("<")[0].strip())
        elif lang == "cpp":
            bc = _first(node, "base_class_clause")
            if bc is not None:
                bases = [_t(c) for c in bc.children if c.type in ("type_identifier", "qualified_identifier")]
        return {"name": name.split("::")[-1], "line": node.start_point[0] + 1, "bases": [b for b in bases if b], "methods": []}

    def _imports(self, node, out) -> None:
        lang, t = self.lang, node.type
        if lang == "go" and t == "import_spec":
            path = _t(_field(node, "path")).strip('"`')
            alias = _t(_field(node, "name"))
            out["imports"].append({"type": "import", "module": path, "names": [alias or path.split("/")[-1]]})
        elif lang == "rust" and t == "use_declaration":
            arg = _field(node, "argument")
            for path, name in self._rust_use_paths(arg, ""):
                out["imports"].append({"type": "use", "module": path, "names": [name] if name else []})
        elif lang == "rust" and t == "mod_item" and _field(node, "body") is None:
            out["imports"].append({"type": "mod", "module": _t(_field(node, "name")), "names": []})
        elif lang == "csharp" and t == "using_directive":
            names = [c for c in node.children if c.type in ("qualified_name", "identifier")]
            if names:
                out["imports"].append({"type": "using", "module": _t(names[-1]), "names": []})
        elif lang == "ruby" and t == "call":
            m = _t(_field(node, "method"))
            if m in ("require", "require_relative", "load"):
                args = _field(node, "arguments")
                s = _first(args, "string") if args is not None else None
                if s is not None:
                    out["imports"].append({"type": m, "module": _t(s).strip("'\""), "names": []})
        elif lang == "php" and t == "namespace_use_clause":
            q = _first(node, "qualified_name", "name")
            if q is not None:
                out["imports"].append({"type": "use", "module": _t(q).lstrip("\\"), "names": [_t(q).split("\\")[-1]]})
        elif lang == "php" and t in ("require_expression", "require_once_expression", "include_expression", "include_once_expression"):
            s = _first(node, "string", "encapsed_string")
            if s is not None:
                out["imports"].append({"type": "require", "module": _t(s).strip("'\""), "names": []})
        elif lang == "kotlin" and t in ("import", "import_header"):
            q = _first(node, "qualified_identifier", "identifier")
            if q is not None:
                full = _t(q)
                pkg, _, name = full.rpartition(".")
                out["imports"].append({"type": "import", "module": pkg, "names": [name]})
        elif lang in ("c", "cpp") and t == "preproc_include":
            p = _field(node, "path")
            if p is not None and p.type == "string_literal":
                out["imports"].append({"type": "include", "module": _t(p).strip('"'), "names": []})

    def _rust_use_paths(self, node, prefix):
        """Expand `a::b::{c, d::E}` into (module_path, item) pairs."""
        if node is None:
            return []
        t = node.type
        if t == "scoped_use_list":
            base = _t(_field(node, "path"))
            full = f"{prefix}::{base}" if prefix and base else (base or prefix)
            res = []
            lst = _field(node, "list")
            for c in (lst.children if lst is not None else []):
                if c.is_named:
                    res.extend(self._rust_use_paths(c, full))
            return res
        if t == "use_as_clause":
            return self._rust_use_paths(_field(node, "path"), prefix)
        if t in ("scoped_identifier", "identifier", "self", "crate", "super"):
            full = f"{prefix}::{_t(node)}" if prefix else _t(node)
            mod, _, name = full.rpartition("::")
            return [(full, name)] if not mod else [(full, name)]
        if t == "use_wildcard":
            return [(f"{prefix}::{_t(node).rstrip(':*')}".strip(":"), "")]
        return []

    def _call(self, node) -> Optional[Dict[str, Any]]:
        lang, t = self.lang, node.type
        line = node.start_point[0] + 1
        name = receiver = None
        if lang in ("go", "rust", "c", "cpp") and t == "call_expression":
            fn = _field(node, "function")
            if fn is None:
                return None
            if fn.type in ("identifier",):
                name = _t(fn)
            elif fn.type == "selector_expression":  # go
                name, receiver = _t(_field(fn, "field")), _t(_field(fn, "operand"))
            elif fn.type == "field_expression":     # rust / c / cpp
                name = _t(_field(fn, "field"))
                v = _field(fn, "value") or _field(fn, "argument")
                receiver = "self" if v is not None and v.type == "self" else (_t(v) if v is not None and v.type == "identifier" else "<expr>")
            elif fn.type in ("scoped_identifier", "qualified_identifier"):
                parts = _t(fn).split("::")
                name, receiver = parts[-1], "::".join(parts[:-1]) or None
            elif fn.type == "generic_function":
                name = _t(_field(fn, "function")).split("::")[-1]
        elif lang == "rust" and t == "macro_invocation":
            return None
        elif lang == "csharp":
            fn = _field(node, "function")
            if fn is None:
                return None
            if fn.type == "identifier":
                name = _t(fn)
            elif fn.type == "member_access_expression":
                name = _t(_field(fn, "name")).split("<")[0]
                ex = _field(fn, "expression")
                receiver = _t(ex) if ex is not None and ex.type in ("identifier", "this_expression", "base_expression") else "<expr>"
                if receiver == "this":
                    receiver = "this"
            elif fn.type == "generic_name":
                name = _t(fn).split("<")[0]
        elif lang == "ruby":
            name = _t(_field(node, "method"))
            rv = _field(node, "receiver")
            if name in ("require", "require_relative", "load", "new"):
                return None
            if rv is not None:
                receiver = "self" if rv.type == "self" else (_t(rv) if rv.type in ("identifier", "constant") else "<expr>")
        elif lang == "php":
            if t == "function_call_expression":
                name = _t(_field(node, "function")).split("\\")[-1]
            elif t in ("member_call_expression", "nullsafe_member_call_expression"):
                name = _t(_field(node, "name"))
                obj = _field(node, "object")
                ot = _t(obj)
                receiver = "this" if ot == "$this" else (ot if obj is not None and obj.type == "variable_name" else "<expr>")
            elif t == "scoped_call_expression":
                name = _t(_field(node, "name"))
                receiver = _t(_field(node, "scope")).split("\\")[-1]
                if receiver in ("self", "static", "parent"):
                    receiver = "this" if receiver != "parent" else "super"
        elif lang == "kotlin":
            first = node.children[0] if node.children else None
            if first is None:
                return None
            if first.type in ("identifier", "simple_identifier"):
                name = _t(first)
            elif first.type == "navigation_expression":
                kids = [c for c in first.children if c.is_named]
                if kids:
                    name = _t(kids[-1]).lstrip(".")
                    head = kids[0]
                    receiver = "this" if _t(head) == "this" else (_t(head) if head.type in ("identifier", "simple_identifier") else "<expr>")
        if not name:
            return None
        call = {"name": name, "line": line, "type": "identifier" if receiver is None else "attribute"}
        if receiver is not None:
            call["receiver"] = receiver
        return call

    def _package(self, node) -> str:
        lang = self.lang
        if lang == "go":
            return _t(_first(node, "package_identifier"))
        if lang == "kotlin":
            return _t(_first(node, "qualified_identifier", "identifier"))
        if lang == "csharp":
            return _t(_field(node, "name"))
        if lang == "php":
            return _t(_field(node, "name")).lstrip("\\")
        return ""
