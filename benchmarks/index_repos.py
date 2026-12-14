"""Build the semantic index for benchmark repos and measure it.

    ../../backend/venv311/bin/python ../index_repos.py qwen3-0.6b flask express zustand gson

Runs the backend's own indexing code in this process (so memory is measured
without the web server) and prints, per repo: code units, units embedded
(vs. reused from the embedding cache), seconds for loading units, embedding
and storing, units per second, and the process's peak resident memory.
Appends the numbers to index_<model>.json.
"""
import json, os, resource, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'backend'))

from app.graph.neo4j_client import Neo4jClient  # noqa: E402
from app.services import embedding_service  # noqa: E402


def rss_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6  # bytes on macOS


def main():
    model, repos = sys.argv[1], sys.argv[2:]
    ids = json.load(open('ids.json'))
    client = Neo4jClient()
    out = {}
    t = time.time()
    embedding_service.get_model(model)
    print(f'model {model}: loaded in {time.time() - t:.1f}s, peak RSS {rss_mb():.0f} MB')
    for k in repos:
        r = embedding_service.index_analysis(client, ids[k], model)
        ups = r['embedded'] / r['seconds']['embed'] if r['seconds']['embed'] else 0
        out[k] = {**r, 'units_per_s': round(ups, 1), 'peak_rss_mb': round(rss_mb())}
        print(f"{k:9} units {r['units']:6}  embedded {r['embedded']:6}  {r['seconds']}  {ups:5.1f} units/s  peak RSS {rss_mb():.0f} MB")
    prev = json.load(open(f'index_{model}.json')) if os.path.exists(f'index_{model}.json') else {}
    json.dump({**prev, **out}, open(f'index_{model}.json', 'w'), indent=1)


if __name__ == '__main__':
    main()
