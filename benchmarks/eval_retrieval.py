"""Retrieval experiments A-E on the frozen question sets.

    python3 ../eval_retrieval.py tuned A            # one mode on the tuned set
    python3 ../eval_retrieval.py tuned A C D E auto  # several modes, side by side
    python3 ../eval_retrieval.py heldout auto        # the held-out set (run once)

Metrics, per category and overall, over unique files in the top 10 results:
  Hit@3      any relevant file in the top 3 (the metric used so far)
  Recall@10  share of the question's relevant files found in the top 10
  MRR        1 / rank of the first relevant file (0 if none in the top 10)
  nDCG@10    binary relevance, ideal = min(#relevant, 10)
  latency    p50 / p95 of the HTTP request, milliseconds
Writes per-question results to results_<set>_<mode>.json for inspection.
"""
import json, math, os, statistics, sys, time, urllib.parse, urllib.request

API = os.environ.get('REPOMIND_API', 'http://localhost:8000')
HERE = os.path.dirname(os.path.abspath(__file__))
CATEGORIES = ['exact', 'conceptual', 'dependency', 'cross_file']


MODEL = os.environ.get('REPOMIND_EVAL_MODEL')          # embedding model key; default = backend's
INPROC = os.environ.get('REPOMIND_INPROC') == '1'       # call the retriever in this process (bake-off)
_retriever = None


def search(aid, query, mode):
    global _retriever
    t = time.perf_counter()
    if INPROC:
        if _retriever is None:
            sys.path.insert(0, os.path.join(HERE, '..', 'backend'))
            from app.graph.neo4j_client import Neo4jClient
            from app.services.hybrid_retriever import HybridRetriever
            _retriever = HybridRetriever(Neo4jClient())
        d = _retriever.search(aid, query, top_k=10, mode=mode, model=MODEL)
    else:
        url = f'{API}/semantic-search-real/{aid}?top_k=10&mode={mode}&query=' + urllib.parse.quote(query)
        if MODEL:
            url += f'&model={MODEL}'
        d = json.load(urllib.request.urlopen(url, timeout=120))
    return d, (time.perf_counter() - t) * 1000


def score(q, results):
    files = []
    for r in results:
        fp = r.get('filePath') or ''
        if fp and fp not in files:
            files.append(fp)
    files = files[:10]
    rel = q['relevant']
    matched_frag = set()
    gains, first = [], None
    for i, fp in enumerate(files):
        frags = {f for f in rel if f in fp} - matched_frag
        g = 1 if frags else 0
        matched_frag |= frags
        gains.append(g)
        if g and first is None:
            first = i + 1
    hit3 = any(any(f in fp for f in rel) for fp in files[:3])
    dcg = sum(g / math.log2(i + 2) for i, g in enumerate(gains))
    idcg = sum(1 / math.log2(i + 2) for i in range(min(len(rel), 10)))
    return {'hit3': float(hit3), 'recall10': len(matched_frag) / len(rel), 'mrr': (1 / first) if first else 0.0,
            'ndcg10': dcg / idcg if idcg else 0.0, 'top3': files[:3]}


def run(qset, mode, ids):
    qs = json.load(open(os.path.join(HERE, 'questions', f'{qset}.json')))
    out = []
    for q in qs:
        d, ms = search(ids[q['repo']], q['query'], mode)
        out.append({**q, **score(q, d.get('results', [])), 'ms': ms, 'route': d.get('route')})
    tag = f'{mode}_{MODEL}' if MODEL else mode
    json.dump(out, open(f'results_{qset}_{tag}.json', 'w'), indent=1)
    return out


def summarize(rows):
    def agg(rs):
        if not rs:
            return None
        ms = sorted(r['ms'] for r in rs)
        return {'n': len(rs), **{m: round(100 * statistics.mean(r[m] for r in rs), 1) for m in ('hit3', 'recall10', 'mrr', 'ndcg10')},
                'p50': round(ms[len(ms) // 2]), 'p95': round(ms[min(len(ms) - 1, int(0.95 * len(ms)))])}
    res = {c: agg([r for r in rows if r['category'] == c]) for c in CATEGORIES}
    res['overall'] = agg(rows)
    return res


def main():
    qset, modes = sys.argv[1], sys.argv[2:] or ['A']
    ids = json.load(open('ids.json'))
    table = {m: summarize(run(qset, m, ids)) for m in modes}
    print(f'{qset}: Hit@3 / Recall@10 / MRR / nDCG@10 (%), latency p50/p95 ms')
    for cat in CATEGORIES + ['overall']:
        line = f'  {cat:11}'
        for m in modes:
            s = table[m][cat]
            line += f" | {m}: " + ('-' if not s else f"{s['hit3']:5.1f} {s['recall10']:5.1f} {s['mrr']:5.1f} {s['ndcg10']:5.1f} ({s['p50']}/{s['p95']}ms, n={s['n']})")
        print(line)
    json.dump(table, open(f'summary_{qset}_{"_".join(modes)}.json', 'w'), indent=1)


if __name__ == '__main__':
    main()
