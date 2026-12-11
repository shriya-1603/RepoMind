"""Python import-edge accuracy: RepoMind FILE_IMPORTS_FILE vs. an ast-based ground truth.

GT rules (Python 3): relative imports resolve against the importing package;
`from pkg import name` depends on pkg/name.py when that submodule exists, else on
pkg/__init__.py; absolute imports resolve to repo packages found under src/ or the
repo root; plain sibling imports only in folders without __init__.py (script dirs).
"""
import ast, json, os, sys, urllib.request
API = __import__('os').environ.get('REPOMIND_API', 'http://localhost:8000')

repo, aid = sys.argv[1], sys.argv[2]
files = []
for dp, dns, fns in os.walk(repo):
    dns[:] = [d for d in dns if not d.startswith('.') and d not in ('node_modules', 'docs')]
    files += [os.path.relpath(os.path.join(dp, f), repo) for f in fns if f.endswith('.py')]
paths = set(files)


def modfile(parts):
    stem = '/'.join(parts)
    for c in (stem + '.py', stem + '/__init__.py'):
        if c in paths:
            return c
    return None


def absolute(mod, importer_dir):
    for root in ([], ['src']):
        hit = modfile(root + mod.split('.'))
        if hit:
            return hit
    if f'{importer_dir}/__init__.py' not in paths:  # script folder
        return modfile((importer_dir.split('/') if importer_dir else []) + mod.split('.'))
    return None


gt = set()
for f in files:
    try:
        tree = ast.parse(open(os.path.join(repo, f), encoding='utf8').read())
    except SyntaxError:
        continue
    d = os.path.dirname(f)
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.Import):
            for a in node.names:
                targets.append(absolute(a.name, d))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = d.split('/') if d else []
                base = base[: len(base) - (node.level - 1)] if node.level > 1 else base
                pkg_parts = base + (node.module.split('.') if node.module else [])
                pkg = modfile(pkg_parts)
            else:
                pkg_parts = None
                pkg = absolute(node.module, d)
                if pkg:
                    pkg_parts = pkg[:-3].split('/') if not pkg.endswith('__init__.py') else pkg.split('/')[:-1]
            if pkg_parts is None:
                continue
            uses_pkg = False
            for a in node.names:
                sub = modfile(pkg_parts + [a.name]) if a.name != '*' else None
                if sub and sub != pkg:
                    targets.append(sub)
                else:
                    uses_pkg = True
            if uses_pkg:
                targets.append(pkg)
        for t in targets:
            if t and t != f:
                gt.add((f, t))

g = json.load(urllib.request.urlopen(f'{API}/graph-real/{aid}'))
rm = {(e['source'].split(':', 2)[2], e['target'].split(':', 2)[2]) for e in g['edges'] if e['type'] == 'FILE_IMPORTS_FILE'}
tp = rm & gt
print(f'{os.path.basename(repo)}: GT edges {len(gt)}, RepoMind {len(rm)}, precision {100*len(tp)/max(1,len(rm)):.1f}%, recall {100*len(tp)/max(1,len(gt)):.1f}%')
for e in sorted(rm - gt)[:8]:
    print('  FP', e)
for e in sorted(gt - rm)[:8]:
    print('  FN', e)
fan = {}
for s, t in rm:
    if s.startswith('src/') and t.startswith('src/'):
        fan[t] = fan.get(t, 0) + 1
print('  top fan-in (src):', sorted(fan.items(), key=lambda x: -x[1])[:4])
