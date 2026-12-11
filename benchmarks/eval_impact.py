"""Impact accuracy vs. tree-sitter ground truth (new /impact-analysis-real shape).

Targets: 10 functions per repo, each defined once in a non-test file, with >= 2 callers.
Flow mirrors the UI: type-ahead (/impact-targets) -> pick the definition -> impact by node id.
"""
import json, random, re, sys, urllib.request, urllib.parse, collections
API = __import__('os').environ.get('REPOMIND_API', 'http://localhost:8000')

IDS = json.load(open('ids.json'))
TEST_RE = re.compile(r'(^|/)(tests?|__tests__|test|examples?|benchmarks?)/|_test\.|\.test\.|\.spec\.|Test\.java$')


def get(path):
    with urllib.request.urlopen(API + path, timeout=120) as r:
        return json.load(r)


def pct(v):
    v = [x for x in v if x is not None]
    return round(100 * sum(v) / len(v), 1) if v else None


def main(k, verbose):
    gt = json.load(open(f'gtc_{k}.json'))
    defs, calls = gt['defs'], gt['calls']
    callers = collections.defaultdict(set)
    for f, caller, callee, *_ in calls:
        callers[callee].add((f, caller))
    cands = []
    for name, files in defs.items():
        if len(files) != 1 or len(name) < 5 or name.startswith('__') or TEST_RE.search(files[0]):
            continue
        c1 = {c for c in callers.get(name, ()) if c[1] != '<module>' and c[1] != name}
        if len(c1) >= 2:
            cands.append(name)
    random.Random(42).shuffle(cands)
    aid = IDS[k]
    rows = []
    for name in cands[:10]:
        deffile = defs[name][0]
        # ground truth: direct callers, then callers up to 3 hops
        lvl = [{c for c in callers[name] if c[1] != name}]
        for _ in range(2):
            nxt = set()
            for (_, cn) in lvl[-1]:
                if cn != '<module>':
                    nxt |= callers.get(cn, set())
            lvl.append(nxt)
        c1 = {c[1] for c in lvl[0] if c[1] != '<module>'}
        call_any = {c[1] for l in lvl for c in l if c[1] != '<module>'}
        files_any = {c[0] for l in lvl for c in l} | {deffile}
        files1 = {c[0] for c in lvl[0]} - {deffile}
        # type-ahead
        opts = get(f'/impact-targets/{aid}?limit=10&q=' + urllib.parse.quote(name))['results']
        pick = next((o for o in opts if o['name'] == name and o['filePath'] == deffile), None)
        if not pick:
            rows.append(dict(name=name, deffile=deffile, typeahead_ok=False)); continue
        d = get(f'/impact-analysis-real/{aid}?target=' + urllib.parse.quote(pick['id']))
        cl = d['callers']
        rm1 = {c['name'] for c in cl if c['hop'] == 1 and c['type'] == 'function'}
        rm_all = {c['name'] for c in cl if c['type'] == 'function'}
        rm_files = {f['path'] for f in d['dependentFiles']}
        rm_files1 = {f['path'] for f in d['dependentFiles'] if f['hop'] == 1}
        rows.append(dict(
            name=name, deffile=deffile, typeahead_ok=True,
            rec1=len(c1 & rm1) / len(c1) if c1 else None,
            prec1=len(rm1 & c1) / len(rm1) if rm1 else None,
            prec_all=len(rm_all & call_any) / len(rm_all) if rm_all else None,
            frec1=len(files1 & rm_files1) / len(files1) if files1 else None,
            fprec=len(rm_files & files_any) / len(rm_files) if rm_files else None,
            missed=sorted(c1 - rm1)[:6], extra=sorted(rm1 - c1)[:6], extra_files=sorted(rm_files - files_any)[:4]))
    json.dump(rows, open(f'ev_impact2_{k}.json', 'w'), indent=1)
    s = dict(typeahead=f"{sum(r['typeahead_ok'] for r in rows)}/{len(rows)}",
             direct_recall=pct(r.get('rec1') for r in rows), direct_precision=pct(r.get('prec1') for r in rows),
             all_hops_precision=pct(r.get('prec_all') for r in rows),
             file_recall=pct(r.get('frec1') for r in rows), file_precision=pct(r.get('fprec') for r in rows))
    print(k, s)
    if verbose:
        for r in rows:
            if r.get('missed') or r.get('extra') or r.get('extra_files'):
                print('   ', r['name'], 'missed', r.get('missed'), 'extra', r.get('extra'), 'extra_files', r.get('extra_files'))
    return s


if __name__ == '__main__':
    v = '-v' in sys.argv
    allres = {k: main(k, v) for k in [a for a in sys.argv[1:] if a != '-v']}
    for m in ['direct_recall', 'direct_precision', 'all_hops_precision', 'file_recall', 'file_precision']:
        print(f"  mean {m}: {pct([allres[k][m] / 100 for k in allres if allres[k][m] is not None])}")
