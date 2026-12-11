"""Independent call-graph ground truth with tree-sitter (name-based callee match).

Usage: python gt_calls.py <repo_dir> <out.json>
Output: {"defs": {name: [file,...]}, "calls": [[file, caller, callee], ...]}
"""
import json, os, re, sys
REPO_JAVA_ROOT = os.environ.get('GT_JAVA_ROOT', 'com.google.gson')
OWN_PKG = '\0'
from tree_sitter import Language, Parser
import tree_sitter_python as tpy, tree_sitter_javascript as tjs, tree_sitter_typescript as tts, tree_sitter_java as tjava

LANGS = {
    '.py': Language(tpy.language()), '.js': Language(tjs.language()), '.mjs': Language(tjs.language()),
    '.cjs': Language(tjs.language()), '.jsx': Language(tjs.language()),
    '.ts': Language(tts.language_typescript()), '.tsx': Language(tts.language_tsx()),
    '.java': Language(tjava.language()),
}
FUNC = {'function_definition', 'function_declaration', 'method_definition', 'method_declaration',
        'constructor_declaration', 'function_expression', 'arrow_function', 'generator_function_declaration'}
CALL = {'call', 'call_expression', 'method_invocation', 'new_expression', 'object_creation_expression'}
SKIP_DIRS = {'node_modules', '.git', 'dist', 'build', 'docs'}


def txt(n, src):
    return src[n.start_byte:n.end_byte].decode('utf8', 'replace')


def func_name(n, src):
    nm = n.child_by_field_name('name')
    if nm is not None:
        return txt(nm, src)
    p = n.parent  # const foo = () => {} / obj.foo = function() {} / {foo: () => {}}
    if p is not None:
        if p.type == 'variable_declarator':
            nn = p.child_by_field_name('name'); return txt(nn, src) if nn else None
        if p.type in ('assignment_expression',):
            left = p.child_by_field_name('left')
            if left is not None:
                if left.type == 'member_expression':
                    pr = left.child_by_field_name('property'); return txt(pr, src) if pr else None
                return txt(left, src)
        if p.type == 'pair':
            k = p.child_by_field_name('key'); return txt(k, src).strip('"\'') if k else None
    return None


def receiver_of(n, src):
    if n.type == 'method_invocation':
        o = n.child_by_field_name('object'); return txt(o, src) if o is not None else ''
    f = n.child_by_field_name('function')
    if f is None:
        return ''
    if f.type == 'attribute':
        o = f.child_by_field_name('object'); return txt(o, src) if o is not None else ''
    if f.type == 'member_expression':
        o = f.child_by_field_name('object'); return txt(o, src) if o is not None else ''
    return ''


# Calls on these receivers are language/runtime APIs, never repository code.
GLOBAL_RECEIVERS = {'JSON', 'Object', 'Array', 'Math', 'Promise', 'console', 'process', 'Buffer', 'Reflect',
                    'Number', 'String', 'Date', 'Symbol', 'path', 'fs', 'url', 'util', 'os', 'crypto', 'qs',
                    'querystring', 'assert', 'http', 'https', 'events', 'zlib', 'net', 'window', 'document',
                    'System', 'Objects', 'Arrays', 'Collections', 'Integer', 'Long', 'Double', 'Boolean', 'Character',
                    'Float', 'Short', 'Byte', 'Thread', 'Class', 'Optional'}


def callee_name(n, src):
    if n.type == 'method_invocation':
        nm = n.child_by_field_name('name'); return txt(nm, src) if nm else None
    if n.type in ('new_expression', 'object_creation_expression'):
        c = n.child_by_field_name('constructor') or n.child_by_field_name('type')
        return txt(c, src).split('.')[-1].split('<')[0] if c else None
    f = n.child_by_field_name('function')
    if f is None:
        return None
    if f.type in ('attribute',):
        a = f.child_by_field_name('attribute'); return txt(a, src) if a else None
    if f.type == 'member_expression':
        p = f.child_by_field_name('property'); return txt(p, src) if p else None
    if f.type == 'identifier':
        return txt(f, src)
    return None


def local_shadows(root, src):
    """Names bound in this file to something that is not a function definition
    (`const useStore = create(...)`, `x = Foo()`): calls to them are local."""
    out = set()
    stack = [root]
    while stack:
        n = stack.pop()
        if n.type == 'variable_declarator':
            nm, val = n.child_by_field_name('name'), n.child_by_field_name('value')
            if nm is not None and nm.type == 'identifier' and (val is None or val.type not in FUNC):
                out.add(txt(nm, src))
        elif n.type == 'assignment' and n.parent is not None and n.parent.type == 'expression_statement':
            left = n.child_by_field_name('left'); right = n.child_by_field_name('right')
            if left is not None and left.type == 'identifier' and (right is None or right.type != 'lambda'):
                out.add(txt(left, src))
        stack.extend(n.children)
    return out


def external_bindings(root, src, ext):
    """Local names bound to code outside the repository (npm packages, JDK
    classes, third-party Python modules)."""
    out = set(); stack = [root]
    while stack:
        n = stack.pop()
        if ext in ('.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx') and n.type == 'variable_declarator':
            nm, val = n.child_by_field_name('name'), n.child_by_field_name('value')
            if nm is not None and val is not None and val.type == 'call_expression':
                t = txt(val, src)
                spec = t[8:].lstrip('\'"`')
                if t.startswith('require(') and not spec.startswith('.') and not spec.startswith(OWN_PKG):
                    out.add(txt(nm, src))
        elif ext in ('.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx') and n.type == 'import_statement':
            t = txt(n, src)
            mod = t.rsplit('from', 1)[-1].strip().strip(';').strip('\'"')
            if not mod.startswith('.') and not (OWN_PKG and mod.startswith(OWN_PKG)):
                for ident in re.findall(r'[A-Za-z_$][\w$]*', t.rsplit('from', 1)[0].replace('import', ' ').replace(' as ', ' ')):
                    if ident not in ('type', 'from'):
                        out.add(ident)
        elif ext == '.java' and n.type == 'import_declaration':
            t = txt(n, src).replace('import', '').replace('static', '').strip(' ;')
            if not t.startswith(REPO_JAVA_ROOT):
                out.add(t.split('.')[-1])
        stack.extend(n.children)
    return out


def walk(root, src, rel, defs, calls, ext=''):
    shadows = local_shadows(root, src)
    external = external_bindings(root, src, ext)
    stack = [(root, None)]
    while stack:
        n, enclosing = stack.pop()
        cur = enclosing
        if n.type in FUNC:
            nm = func_name(n, src)
            if nm:
                defs.setdefault(nm, []).append(rel)
                cur = nm
        elif n.type in CALL:
            c = callee_name(n, src)
            rcv = receiver_of(n, src) if c else ''
            root = rcv.split('.')[0].split('(')[0]
            skip = (not c or root in GLOBAL_RECEIVERS
                    or (not rcv and (c in shadows or c in external))  # local variable / external import
                    or (rcv and root in external))                    # method of an external module/class
            if not skip:
                calls.append([rel, enclosing or '<module>', c, n.start_point[0] + 1, rcv[:60]])
        for ch in n.children:
            stack.append((ch, cur))


def main(repo, out):
    global OWN_PKG
    try:
        OWN_PKG = json.load(open(os.path.join(repo, 'package.json'))).get('name') or '\0'
    except Exception:
        OWN_PKG = '\0'
    defs, calls = {}, []
    for dp, dns, fns in os.walk(repo):
        dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith('.')]
        for fn in fns:
            ext = os.path.splitext(fn)[1]
            if ext not in LANGS or fn.endswith('.d.ts'):
                continue
            p = os.path.join(dp, fn); rel = os.path.relpath(p, repo)
            src = open(p, 'rb').read()
            tree = Parser(LANGS[ext]).parse(src)
            walk(tree.root_node, src, rel, defs, calls, ext)
    json.dump({'defs': defs, 'calls': calls}, open(out, 'w'))
    print(repo, 'defs', len(defs), 'calls', len(calls))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
