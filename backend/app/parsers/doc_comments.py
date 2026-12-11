"""Leading doc comments and body snippets for tree-sitter definitions.

Python keeps docs in the body (docstrings); JS/TS, Java and most other
languages put them in a comment right above the definition (JSDoc, Javadoc,
`//` blocks). Search ranks on this text, so every parser should store it.
"""
from __future__ import annotations

import re
from typing import Optional

# Nodes that wrap a definition without being the statement the comment sits on.
_WRAPPERS = {
    "export_statement", "lexical_declaration", "variable_declaration", "variable_declarator",
    "assignment_expression", "expression_statement", "pair", "public_field_definition",
    "field_definition", "decorated_definition", "modifiers",
}
_COMMENT_TYPES = {"comment", "block_comment", "line_comment"}
_TAG_LINE = re.compile(r"^@(param|returns?|throws?|type|template|typedef|private|public|api|example|see|since|deprecated)\b")


def _clean(raw: str) -> str:
    lines = []
    for line in raw.splitlines():
        s = line.strip()
        s = re.sub(r"^(/\*\*?|\*/|\*|//+|#)", "", s).strip()
        s = re.sub(r"\*/$", "", s).strip()
        if not s or _TAG_LINE.match(s):
            continue
        # {@link Foo} / {@code bar} → Foo / bar
        s = re.sub(r"\{@\w+\s+([^}]*)\}", r"\1", s)
        lines.append(s)
    return " ".join(lines).strip()


def leading_doc(node, source: bytes, max_len: int = 1000) -> str:
    """The comment block immediately above `node` (or above its wrapping statement)."""
    anchor = node
    while anchor.parent is not None and anchor.parent.type in _WRAPPERS:
        anchor = anchor.parent
    # Java puts annotations/modifiers inside the declaration; comments precede it.
    parts = []
    expected_row = anchor.start_point[0]
    sib = anchor.prev_sibling
    # One blank line between the comment and the code is common (express style).
    gap = 2
    if sib is not None and sib.type in _COMMENT_TYPES and sib.end_point[0] < expected_row - gap:
        # Annotations / decorators between the doc comment and the declaration
        between = source[sib.end_byte:anchor.start_byte].decode("utf-8", "replace")
        if all(not ln.strip() or ln.strip().startswith("@") for ln in between.splitlines()):
            expected_row = sib.end_point[0] + 1
    while sib is not None and sib.type in _COMMENT_TYPES and sib.end_point[0] >= expected_row - gap:
        gap = 1
        parts.append(source[sib.start_byte:sib.end_byte].decode("utf-8", "replace"))
        expected_row = sib.start_point[0]
        sib = sib.prev_sibling
        if sib is not None and sib.type not in _COMMENT_TYPES:
            break
    if not parts:
        return ""
    text = _clean("\n".join(reversed(parts)))
    # Skip license headers and lint directives
    if text.lower().startswith(("copyright", "eslint", "prettier", "@ts-", "istanbul")):
        return ""
    return text[:max_len]


def body_snippet(node, source: bytes, max_len: int = 400) -> str:
    body: Optional[object] = node.child_by_field_name("body")
    target = body if body is not None else node
    return source[target.start_byte:target.end_byte].decode("utf-8", "replace")[:max_len].strip()
