"""Tree-sitter JavaScript/TypeScript parser for extracting code structure.

Handles .js, .jsx, .ts, .tsx files using the appropriate tree-sitter grammar.
Flow-typed .js files are parsed with the TypeScript grammar after a light rewrite.
"""

import re
from app.parsers.doc_comments import body_snippet, leading_doc
from typing import Dict, List, Optional, Any

try:
    import tree_sitter as ts
    from tree_sitter import Language
    import tree_sitter_javascript as tsjs
    import tree_sitter_typescript as tst
except ImportError:
    raise ImportError(
        "tree-sitter-javascript and tree-sitter-typescript are required. "
        "Install with: pip install tree-sitter tree-sitter-javascript tree-sitter-typescript"
    )

# JS grammar node type → is class-like
_CLASS_TYPES = {
    "class_declaration",
    "class",
    "abstract_class_declaration",
    "interface_declaration",   # TS
}

# Function-like node types
_FUNCTION_TYPES = {
    "function_declaration",
    "function",
    "function_expression",
    "generator_function",
    "generator_function_declaration",
    "arrow_function",
    "method_definition",
    "function_signature",        # TS interface method
    "abstract_method_signature", # TS
}

# Words that can never be a function name. Error recovery on code the grammar
# can't read (e.g. Flow types) used to produce "functions" called if/for/return.
_RESERVED = {
    "if", "else", "for", "while", "do", "switch", "case", "default", "return", "break",
    "continue", "try", "catch", "finally", "throw", "new", "delete", "typeof", "instanceof",
    "void", "in", "of", "var", "let", "const", "function", "class", "extends", "super",
    "this", "import", "export", "yield", "await", "with", "debugger", "null", "true", "false",
}

# Flow (used by React and other Meta projects) is close enough to TypeScript that, after a
# few line-preserving rewrites of Flow-only syntax, the TypeScript grammar parses it.
_FLOW_FN_TYPE = re.compile(r'(?<=[(:|,=<?]) ?(\s*)([A-Z][\w$]*(?:<[^<>()=]*>)?|mixed|void|string|number|boolean)(\s*)=>')


def _deflow(code: str) -> str:
    """Rewrite Flow-only type syntax into TypeScript syntax. Never adds or removes
    newlines, so line numbers stay exact."""
    code = code.replace("{|", "{ ").replace("|}", " }")
    code = re.sub(r"(:\s*)\?(?=[A-Za-z_$({\[])", r"\1 ", code)            # x: ?T
    code = re.sub(r"([<,|(]\s*)\?(?=[A-Za-z_$({\[])", r"\1 ", code)       # Array<?T>
    code = re.sub(r"\bimport typeof\b", "import type", code)
    code = re.sub(r"\b(export\s+)?opaque type\b", lambda m: (m.group(1) or "") + "type", code)
    code = code.replace("%checks", "")
    code = code.replace("(void)", "()")
    code = re.sub(r"\bmixed\b", "unknown", code)
    def _fn_type(m):
        # "(x): R => body" is an arrow function's return type, not a Flow function type
        before = code[:m.start()].rstrip()
        if before.endswith(":") and before[:-1].rstrip().endswith(")"):
            return m.group(0)
        return f"{m.group(1)}(_: {m.group(2)}){m.group(3)}=>"
    code = _FLOW_FN_TYPE.sub(_fn_type, code)  # A => B  →  (_: A) => B
    code = re.sub(r"<([A-Z][\w$]*):", r"<\1 extends", code)                 # <T: Bound>
    return code


def _error_count(root) -> int:
    n, stack = 0, [root]
    while stack:
        x = stack.pop()
        if x.type == "ERROR" or x.is_missing:
            n += 1
        if x.has_error:
            stack.extend(x.children)
    return n


# Import node types
_IMPORT_TYPES = {
    "import_statement",
    "import_declaration",  # TS uses this too
}


class JSTSParser:
    """Parse JS/TS files using tree-sitter."""

    def __init__(self, language: str = "typescript"):
        """
        Args:
            language: one of 'javascript', 'typescript', 'tsx'
        """
        if language == "javascript":
            lang_capsule = tsjs.language()
        elif language == "tsx":
            lang_capsule = tst.language_tsx()
        else:
            lang_capsule = tst.language_typescript()

        self.language_name = language
        lang = Language(lang_capsule)
        self._parser = ts.Parser()
        self._parser.language = lang
        # Plain .js files may be Flow-typed: keep TS grammars to retry with
        self._fallbacks = []
        if language == "javascript":
            for capsule in (tst.language_tsx(), tst.language_typescript()):
                fp = ts.Parser()
                fp.language = Language(capsule)
                self._fallbacks.append(fp)

    def _parse(self, source_code: str):
        """Parse; for JavaScript with syntax errors (often Flow types), also try the
        TypeScript grammars on a Flow→TS rewrite and keep whichever tree has the
        fewest errors."""
        tree = self._parser.parse(source_code.encode("utf-8"))
        if not self._fallbacks or not tree.root_node.has_error:
            return tree, source_code
        best = (_error_count(tree.root_node), tree, source_code)
        rewritten = _deflow(source_code)
        for fp in self._fallbacks:
            t = fp.parse(rewritten.encode("utf-8"))
            e = _error_count(t.root_node)
            if e < best[0]:
                best = (e, t, rewritten)
                if e == 0:
                    break
        return best[1], best[2]

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def parse_file(self, file_path: str) -> Dict[str, Any]:
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                source_code = f.read()
        except Exception as e:
            return {"error": f"Failed to read {file_path}: {str(e)}", "file": file_path}

        try:
            tree, source_code = self._parse(source_code)
            root = tree.root_node
            return {
                "file": file_path,
                "functions": self._extract_functions(root, source_code),
                "classes": self._extract_classes(root, source_code),
                "imports": self._extract_imports(root, source_code),
                "inheritance": self._extract_inheritance(root, source_code),
                "calls": self._extract_calls(root, source_code),
            }
        except Exception as e:
            return {"error": f"Failed to parse {file_path}: {str(e)}", "file": file_path}

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _text(node) -> str:
        return node.text.decode("utf-8") if node.text else ""

    def _extract_functions(self, root, source_code: str) -> List[Dict[str, Any]]:
        functions = []
        seen: set = set()
        src_b = source_code.encode("utf-8")

        def traverse(node, depth: int = 0):
            if node.type in _FUNCTION_TYPES:
                name = self._get_function_name(node)
                # Every definition is kept (same-named functions get distinct ids later)
                key = (name, node.start_point[0])
                if name and key not in seen and name not in _RESERVED:
                    seen.add(key)
                    functions.append({
                        "name": name,
                        "line": node.start_point[0] + 1,
                        # End line lets calls be credited to the function that
                        # actually contains them.
                        "end_line": node.end_point[0] + 1,
                        "params": self._get_params(node),
                        "decorators": [],
                        "classname": self._enclosing_class_name(node) if node.type == "method_definition" else "",
                        "docstring": leading_doc(node, src_b),
                        "body_snippet": body_snippet(node, src_b),
                    })
            for child in node.children:
                traverse(child, depth + 1)

        traverse(root)
        return functions

    def _enclosing_class_name(self, node) -> str:
        p = node.parent
        while p is not None:
            if p.type in _CLASS_TYPES:
                for c in p.children:
                    if c.type in ("identifier", "type_identifier"):
                        return self._text(c)
                return ""
            p = p.parent
        return ""

    def _get_function_name(self, node) -> Optional[str]:
        """Extract the name of a function/method node."""
        # function_declaration → look for identifier child
        # method_definition → first identifier child
        # arrow_function assigned to variable: handled via parent in lexical_declaration
        # An arrow function's own identifier child is its parameter (x => …), never
        # its name, so arrows are named only from where they are assigned.
        if node.type != "arrow_function":
            for child in node.children:
                if child.type == "identifier":
                    return self._text(child)
                if child.type == "property_identifier":
                    return self._text(child)
        # Anonymous function / arrow: the name is on the parent
        if node.type in ("arrow_function", "function", "function_expression") and node.parent:
            p = node.parent
            if p.type in ("variable_declarator",):
                for c in p.children:
                    if c.type == "identifier":
                        return self._text(c)
            # res.send = function () {}  /  exports.foo = () => {}
            if p.type == "assignment_expression":
                left = p.child_by_field_name("left")
                if left is not None and left.type == "member_expression":
                    prop = left.child_by_field_name("property")
                    if prop is not None:
                        return self._text(prop)
                if left is not None and left.type == "identifier":
                    return self._text(left)
            # { foo: function () {} }  /  { foo: () => {} }
            if p.type == "pair":
                key = p.child_by_field_name("key")
                if key is not None:
                    return self._text(key).strip("'\"")
            # class Foo { handler = () => {} }
            if p.type in ("public_field_definition", "field_definition"):
                prop = p.child_by_field_name("name") or p.child_by_field_name("property")
                if prop is not None:
                    return self._text(prop)
        return None

    def _get_params(self, node) -> List[str]:
        params = []
        for child in node.children:
            if child.type in ("formal_parameters", "parameters"):
                for sub in child.children:
                    if sub.type in ("identifier", "required_parameter", "optional_parameter"):
                        ident = sub if sub.type == "identifier" else next(
                            (c for c in sub.children if c.type == "identifier"), None
                        )
                        if ident:
                            params.append(self._text(ident))
        return params

    def _extract_classes(self, root, source_code: str) -> List[Dict[str, Any]]:
        classes = []
        src_b = source_code.encode("utf-8")

        def traverse(node):
            if node.type in _CLASS_TYPES:
                name = None
                methods = []
                for child in node.children:
                    if child.type == "identifier" and name is None:
                        name = self._text(child)
                    elif child.type == "type_identifier" and name is None:
                        name = self._text(child)
                    elif child.type == "class_body":
                        methods = self._extract_method_names(child)
                if name:
                    classes.append({
                        "name": name,
                        "line": node.start_point[0] + 1,
                        "bases": [],
                        "methods": methods,
                        "docstring": leading_doc(node, src_b),
                    })
            for child in node.children:
                traverse(child)

        traverse(root)
        return classes

    def _extract_method_names(self, body_node) -> List[str]:
        names = []
        for child in body_node.children:
            if child.type == "method_definition":
                for sub in child.children:
                    if sub.type in ("property_identifier", "identifier"):
                        names.append(self._text(sub))
                        break
        return names

    def _extract_imports(self, root, source_code: str) -> List[Dict[str, Any]]:
        imports = []

        def traverse(node):
            if node.type == "import_statement":
                module = ""
                names = []
                for child in node.children:
                    if child.type == "string":
                        # strip quotes
                        module = self._text(child).strip("\"'`")
                    elif child.type in ("import_clause", "named_imports", "namespace_import"):
                        names = self._extract_import_names(child)
                    elif child.type == "identifier":
                        names.append(self._text(child))
                if module:
                    imports.append({
                        "type": "import",
                        "module": module,
                        "names": names,
                    })
            elif node.type == "export_statement":
                # export { a } from './x'  /  export * from './x'
                module = ""
                names = []
                for child in node.children:
                    if child.type == "string":
                        module = self._text(child).strip("\"'`")
                    elif child.type == "export_clause":
                        for spec in child.children:
                            if spec.type == "export_specifier":
                                for sub in spec.children:
                                    if sub.type in ("identifier", "property_identifier"):
                                        names.append(self._text(sub))
                                        break
                if module:
                    imports.append({"type": "reexport", "module": module, "names": names})
            elif node.type == "call_expression" and node.children:
                # require('./x')  /  import('./x')
                fn = node.children[0]
                if (fn.type == "identifier" and self._text(fn) == "require") or fn.type == "import":
                    args = node.child_by_field_name("arguments")
                    first = None
                    if args is not None:
                        first = next((c for c in args.children if c.type not in ("(", ")", ",")), None)
                    if first is not None and first.type == "string":
                        names = []
                        decl = node.parent
                        if decl is not None and decl.type == "variable_declarator":
                            target = decl.child_by_field_name("name")
                            if target is not None and target.type == "identifier":
                                names = [self._text(target)]
                            elif target is not None and target.type == "object_pattern":
                                for c in target.children:
                                    if c.type == "shorthand_property_identifier_pattern":
                                        names.append(self._text(c))
                        imports.append({
                            "type": "require" if fn.type == "identifier" else "dynamic_import",
                            "module": self._text(first).strip("\"'`"),
                            "names": names,
                        })
            for child in node.children:
                traverse(child)

        traverse(root)
        return imports

    def _extract_import_names(self, node) -> List[str]:
        names = []
        for child in node.children:
            if child.type == "identifier":
                names.append(self._text(child))
            elif child.type == "named_imports":
                names.extend(self._extract_import_names(child))
            elif child.type == "import_specifier":
                for sub in child.children:
                    if sub.type in ("identifier", "property_identifier"):
                        names.append(self._text(sub))
                        break
            elif child.type == "namespace_import":
                for sub in child.children:
                    if sub.type == "identifier":
                        names.append(self._text(sub))
        return names

    def _extract_inheritance(self, root, source_code: str) -> List[Dict[str, Any]]:
        inheritance = []

        def traverse(node):
            if node.type in _CLASS_TYPES:
                name = None
                bases = []
                for child in node.children:
                    if child.type in ("identifier", "type_identifier") and name is None:
                        name = self._text(child)
                    elif child.type == "class_heritage":
                        # "extends Foo" / "implements Bar"
                        for sub in child.children:
                            if sub.type in ("identifier", "type_identifier"):
                                bases.append(self._text(sub))
                            elif sub.type == "extends_clause":
                                for s2 in sub.children:
                                    if s2.type in ("identifier", "type_identifier"):
                                        bases.append(self._text(s2))
                            elif sub.type == "implements_clause":
                                for s2 in sub.children:
                                    if s2.type in ("identifier", "type_identifier"):
                                        bases.append(self._text(s2))
                if name and bases:
                    inheritance.append({"class": name, "inherits_from": bases})
            for child in node.children:
                traverse(child)

        traverse(root)
        return inheritance

    def _extract_calls(self, root, source_code: str) -> List[Dict[str, Any]]:
        calls = []
        seen: set = set()

        def traverse(node):
            if node.type == "call_expression":
                fn_node = node.children[0] if node.children else None
                if fn_node:
                    name = None
                    receiver = None
                    if fn_node.type == "identifier":
                        name = self._text(fn_node)
                    elif fn_node.type == "member_expression":
                        obj = fn_node.child_by_field_name("object")
                        prop = fn_node.child_by_field_name("property")
                        if prop is not None:
                            name = self._text(prop)
                        if obj is not None and obj.type in ("identifier", "this"):
                            receiver = self._text(obj)
                        elif obj is not None:
                            receiver = "<expr>"
                    line = node.start_point[0] + 1
                    # One entry per call site (deduplicating by name alone kept
                    # only the first caller of each function in a file).
                    key = (name, receiver, line)
                    if name and key not in seen and name != "require":
                        if receiver is None:
                            calls.append({"name": name, "line": line, "type": "identifier"})
                        else:
                            calls.append({"name": name, "line": line, "type": "attribute", "receiver": receiver})
                        seen.add(key)
            elif node.type == "new_expression":
                # `new Foo(...)` / `new ns.Foo(...)` instantiates class Foo
                ctor = node.child_by_field_name("constructor")
                if ctor is not None:
                    name = self._text(ctor).split(".")[-1].split("<")[0]
                    line = node.start_point[0] + 1
                    key = (name, "new", line)
                    if name and name.isidentifier() and key not in seen:
                        calls.append({"name": name, "line": line, "type": "identifier", "constructor": True})
                        seen.add(key)
            for child in node.children:
                traverse(child)

        traverse(root)
        return calls
