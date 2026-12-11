#!/usr/bin/env bash
# Reproduce RepoMind's accuracy numbers against a running backend (default http://localhost:8000).
# Clones the benchmark repos into benchmarks/.work, analyzes them through the API, builds the
# independent ground truth, and runs every evaluator.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .work && cd .work
PY="${PY:-../../backend/venv/bin/python}"   # needs the tree-sitter packages from backend/requirements.txt

for r in pallets/flask expressjs/express pmndrs/zustand google/gson psf/requests axios/axios; do
  [ -d "gt/$(basename "$r")" ] || git clone -q "https://github.com/$r" "gt/$(basename "$r")"
done

python3 ../analyze_repos.py
id() { python3 -c "import json; print(json.load(open('ids.json'))['$1'])"; }

echo "== Python import links (ast ground truth)"
for k in flask requests; do python3 ../eval_python_imports.py "gt/$k" "$(id "$k")" | head -1; done

echo "== Impact analysis (tree-sitter call-graph ground truth)"
for k in flask express zustand gson; do "$PY" ../ground_truth_calls.py "gt/$k" "gtc_$k.json"; done
python3 ../eval_impact.py flask express zustand gson

echo "== Code search (100 queries)"
python3 ../eval_search.py
echo "== Code search, held-out repos (30 queries)"
python3 ../eval_search_holdout.py

echo "== Commit history (vs git log)"
python3 ../eval_commits.py
