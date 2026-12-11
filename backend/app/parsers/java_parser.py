"""Tree-sitter Java parser for extracting code structure."""

from app.parsers.doc_comments import body_snippet, leading_doc
from typing import Dict, List, Optional, Any

try:
    import tree_sitter as ts
    from tree_sitter import Language
    import tree_sitter_java as tsj
except ImportError:
    raise ImportError(
        "tree-sitter-java is required. Install with: pip install tree-sitter tree-sitter-java"
    )


class JavaParser:
    """Parse Java files using tree-sitter."""

    def __init__(self):
        java_lang_capsule = tsj.language()
        self.language = Language(java_lang_capsule)
        self.parser = ts.Parser()
        self.parser.language = self.language

    def parse_file(self, file_path: str) -> Dict[str, Any]:
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                source_code = f.read()
        except Exception as e:
            return {"error": f"Failed to read {file_path}: {str(e)}", "file": file_path}

        try:
            tree = self.parser.parse(source_code.encode("utf-8"))
            root = tree.root_node
            return {
                "file": file_path,
                "functions": self._extract_methods(root, source_code),
                "classes": self._extract_classes(root, source_code),
                "imports": self._extract_imports(root, source_code),
                "inheritance": self._extract_inheritance(root, source_code),
                "calls": self._extract_calls(root, source_code),
                "package": self._package(root),
                "var_types": self.extract_var_types(root),
            }
        except Exception as e:
            return {"error": f"Failed to parse {file_path}: {str(e)}", "file": file_path}

    # ------------------------------------------------------------------
    # Extraction helpers
    # ------------------------------------------------------------------

    def _package(self, root) -> str:
        for c in root.children:
            if c.type == "package_declaration":
                return self._text(c).replace("package", "", 1).strip().rstrip(";").strip()
        return ""

    def _text(self, node) -> str:
        return node.text.decode("utf-8") if node.text else ""

    def _extract_classes(self, root, source_code: str) -> List[Dict[str, Any]]:
        classes = []
        self._walk_for_types(root, {"class_declaration", "interface_declaration", "enum_declaration",
                                    "annotation_type_declaration", "record_declaration"}, classes, self._make_class,
                             source_code)
        return classes

    def _make_class(self, node, source_code: str) -> Optional[Dict[str, Any]]:
        name = None
        methods = []
        for child in node.children:
            if child.type == "identifier":
                name = self._text(child)
            elif child.type == "class_body":
                methods = self._extract_method_names_from_body(child)
        if name:
            return {
                "name": name,
                "line": node.start_point[0] + 1,
                "bases": [],
                "methods": methods,
                "docstring": leading_doc(node, source_code.encode("utf-8")),
            }
        return None

    def _extract_method_names_from_body(self, body_node) -> List[str]:
        methods = []
        for child in body_node.children:
            if child.type == "method_declaration":
                for sub in child.children:
                    if sub.type == "identifier":
                        methods.append(self._text(sub))
                        break
            elif child.type == "constructor_declaration":
                for sub in child.children:
                    if sub.type == "identifier":
                        methods.append(self._text(sub))
                        break
        return methods

    def _extract_methods(self, root, source_code: str) -> List[Dict[str, Any]]:
        methods = []
        src_b = source_code.encode("utf-8")

        def traverse(node):
            if node.type in ("method_declaration", "constructor_declaration"):
                name = None
                params = []
                for child in node.children:
                    if child.type == "identifier":
                        name = self._text(child)
                    elif child.type == "formal_parameters":
                        params = self._extract_formal_params(child)
                if name:
                    methods.append({
                        "name": name,
                        "line": node.start_point[0] + 1,
                        "end_line": node.end_point[0] + 1,
                        "params": params,
                        "decorators": [],
                        "classname": self._enclosing_class(node),
                        "docstring": leading_doc(node, src_b),
                        "body_snippet": body_snippet(node, src_b),
                    })
            for child in node.children:
                traverse(child)

        traverse(root)
        return methods

    def _enclosing_class(self, node) -> str:
        p = node.parent
        while p is not None:
            if p.type in ("class_declaration", "interface_declaration", "enum_declaration", "record_declaration"):
                for c in p.children:
                    if c.type == "identifier":
                        return self._text(c)
            p = p.parent
        return ""

    def extract_var_types(self, root) -> Dict[str, str]:
        """Declared type of each field, parameter and local variable name in the
        file (file-wide, last one wins). Used to resolve `x.method()` calls."""
        types: Dict[str, str] = {}

        def type_name(t) -> str:
            txt = self._text(t)
            return txt.split("<")[0].split(".")[-1].strip()

        def traverse(node):
            if node.type in ("field_declaration", "local_variable_declaration"):
                t = node.child_by_field_name("type")
                if t is not None:
                    for c in node.children:
                        if c.type == "variable_declarator":
                            nm = c.child_by_field_name("name")
                            if nm is not None:
                                types[self._text(nm)] = type_name(t)
            elif node.type in ("formal_parameter", "spread_parameter"):
                t = node.child_by_field_name("type")
                nm = node.child_by_field_name("name")
                if t is not None and nm is not None:
                    types[self._text(nm)] = type_name(t)
            for c in node.children:
                traverse(c)

        traverse(root)
        return types

    def _extract_formal_params(self, params_node) -> List[str]:
        params = []
        for child in params_node.children:
            if child.type == "formal_parameter":
                # last identifier is the param name
                idents = [c for c in child.children if c.type == "identifier"]
                if idents:
                    params.append(self._text(idents[-1]))
        return params

    def _extract_imports(self, root, source_code: str) -> List[Dict[str, Any]]:
        imports = []
        for child in root.children:
            if child.type == "import_declaration":
                text = self._text(child).strip()
                # "import com.example.Foo;" or "import static ..."
                module = text.removeprefix("import").removesuffix(";").strip()
                static = module.startswith("static")
                if static:
                    module = module.removeprefix("static").strip()
                parts = module.split(".")
                imports.append({
                    "type": "import",
                    "module": ".".join(parts[:-1]) if len(parts) > 1 else module,
                    "names": [parts[-1]] if parts else [],
                })
        return imports

    def _extract_inheritance(self, root, source_code: str) -> List[Dict[str, Any]]:
        inheritance = []

        def traverse(node):
            if node.type in ("class_declaration", "interface_declaration"):
                name = None
                bases = []
                for child in node.children:
                    if child.type == "identifier" and name is None:
                        name = self._text(child)
                    elif child.type == "superclass":
                        for sub in child.children:
                            if sub.type == "type_identifier":
                                bases.append(self._text(sub))
                    elif child.type == "super_interfaces":
                        for sub in child.children:
                            if sub.type in ("type_list", "interface_type_list"):
                                for t in sub.children:
                                    if t.type == "type_identifier":
                                        bases.append(self._text(t))
                if name and bases:
                    inheritance.append({"class": name, "inherits_from": bases})
            for child in node.children:
                traverse(child)

        traverse(root)
        return inheritance

    def _extract_calls(self, root, source_code: str) -> List[Dict[str, Any]]:
        calls = []

        def traverse(node):
            if node.type == "method_invocation":
                # One entry per call site; `obj.m()` keeps its receiver so the
                # call can be resolved through obj's declared type.
                nm = node.child_by_field_name("name")
                obj = node.child_by_field_name("object")
                if nm is not None:
                    call = {"name": self._text(nm), "line": node.start_point[0] + 1}
                    if obj is None:
                        call["type"] = "identifier"
                    else:
                        call["type"] = "attribute"
                        if obj.type == "this":
                            call["receiver"] = "this"
                        elif obj.type == "super":
                            call["receiver"] = "super"
                        elif obj.type == "identifier":
                            call["receiver"] = self._text(obj)
                        else:
                            call["receiver"] = "<expr>"
                    calls.append(call)
            elif node.type == "object_creation_expression":
                t = node.child_by_field_name("type")
                if t is not None:
                    calls.append({"name": self._text(t).split("<")[0].split(".")[-1],
                                  "line": node.start_point[0] + 1, "type": "identifier", "constructor": True})
            for child in node.children:
                traverse(child)

        traverse(root)
        return calls

    # ------------------------------------------------------------------
    # Generic walker
    # ------------------------------------------------------------------

    def _walk_for_types(self, node, target_types: set, results: list, maker, source_code: str = ""):
        if node.type in target_types:
            item = maker(node, source_code)
            if item:
                results.append(item)
        for child in node.children:
            self._walk_for_types(child, target_types, results, maker, source_code)
