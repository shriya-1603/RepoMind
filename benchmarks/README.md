# Accuracy benchmarks

Scripts that measure RepoMind's results against an independent source of truth.
They talk to a running backend over its HTTP API, exactly as the app does.

```bash
# backend running on :8000 (see the main README); optional: a signed-in user's token
export REPOMIND_TOKEN=...      # anonymous analysis is limited to 5 per hour; this run analyzes 6 repos
./benchmarks/run_all.sh
```

| Script | Feature | Ground truth |
|---|---|---|
| `eval_python_imports.py` | file → file import links (graph, dashboard) | Python's own `ast` module with Python 3 import rules |
| `ground_truth_calls.py` + `eval_impact.py` | Impact Analysis: callers and affected files | call graph built independently with tree-sitter; calls on runtime globals, external packages and local variables excluded |
| `eval_search.py` | Code Search: right file in the top 3 / top 1 | 100 questions (25 per repo) with the files that answer them, checked by hand |
| `eval_search_holdout.py` | Code Search on repos never used for tuning | 30 more questions on psf/requests and axios |
| `eval_commits.py` | Commit History | `git log` (order, author, date, message; files and line counts with merges diffed against their first parent) |
| `build_questions.py` + `eval_retrieval.py` | Retrieval modes A–E and the router, per question category (Hit@3, Recall@10, MRR, nDCG@10, latency) | frozen question sets in `questions/` (168 tuned, 60 held-out); see [results/phase1.md](results/phase1.md) |
| `index_repos.py`, `bench_models.py` | Embedding index build time and memory; model latency and GPU memory on this machine | measured |

Repos: pallets/flask (Python), expressjs/express (JavaScript), pmndrs/zustand (TypeScript),
google/gson (Java); held out: psf/requests, axios/axios. Results depend on each repo's
current `HEAD`, so numbers can move slightly as those projects change.

The ground truth is itself static analysis. It is independent of RepoMind's parser,
but name-based in places, so a few "misses" in the output are ground-truth errors;
`eval_impact.py -v` prints every disagreement for inspection.
