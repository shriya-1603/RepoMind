# Phase 1: semantic and graph-enhanced retrieval

**Question:** does adding local embeddings, a reranker and graph expansion to
RepoMind's keyword search (which already reached 91% top-3) actually help,
and for which kinds of questions?

Machine: Apple M5 MacBook Air, 16 GB RAM, Neo4j 5.26 in Docker (7.75 GB VM).
Models: `Qwen/Qwen3-Embedding-0.6B`, `Qwen/Qwen3-Reranker-0.6B`,
`jinaai/jina-embeddings-v2-base-code` (all Apache-2.0, run locally; no API calls).

## Method

* **Questions** (`questions/`, frozen in git before any experiment ran):
  tuned set 168 (flask, express, zustand, gson) and held-out set 60 (click,
  javapoet, axios). Four categories: exact symbol, conceptual, dependency
  ("what calls X", answers from the independent tree-sitter call graph) and
  cross-file. See `build_questions.py`.
* **Metrics** (`eval_retrieval.py`), over unique files in the top 10:
  Hit@3, Recall@10, MRR, nDCG@10, latency p50/p95.
* **Modes** (`backend/app/services/hybrid_retriever.py`):
  A keyword (BM25F, the existing search) · B vector only · C A + B with
  reciprocal rank fusion · D C + reranker · E D + graph neighbours of the top
  results · auto rule-based router.

## Results, tuned set (n = 168)

Hit@3 / MRR (%), p50 latency.

| Category (n) | A | B | C | D (20) | D (10) | E | **auto (final)** |
|---|---|---|---|---|---|---|---|
| exact (27) | 100 / 90 | 100 / 92 | 100 / 96 | 100 / 96 | 100 / 96 | 100 / 96 | **100 / 96** |
| conceptual (97) | 93.8 / 87 | 92.8 / 80 | 94.8 / 88 | 95.9 / 88 | 95.9 / 88.5 | 94.8 / 88 | **95.9 / 91** |
| dependency (24) | 54.2 / 32 | 79.2 / 48 | 75.0 / 41 | 87.5 / 48 | 87.5 / 47 | 91.7 / 48 | **95.8 / 79** |
| cross-file (20) | 85.0 / 81 | 80.0 / 73 | 95.0 / 85 | 95.0 / 82 | 95.0 / 85 | 95.0 / 85 | **95.0 / 87** |
| **overall** | 88.1 / 79 | 90.5 / 77 | 92.9 / 82 | 95.2 / 83 | 95.2 / 83 | 95.2 / 83 | **96.4 / 90** |
| Recall@10 / nDCG@10 | 85.0 / 78.2 | 81.1 / 72.9 | 87.0 / 80.1 | 86.4 / 79.7 | 87.0 / 80.6 | 88.0 / 81.3 | **94.3 / 89.1** |
| latency p50 / p95 | 2 / 37 ms | 40 / 341 ms | 53 / 81 ms | 2.2 / 2.8 s | 1.4 / 1.9 s | 2.3 / 3.3 s | **25 / 38 ms** |

## Held-out set (n = 60), A vs. the final router

| Category (n) | A | auto, run 1 | auto, run 2 (after the fusion fix, see below) |
|---|---|---|---|
| exact (15) | 100 / 96 | 100 / 100 | 100 / 100 |
| conceptual (15) | 80.0 / 75 | 100 / 90 | 100 / 93 |
| dependency (15) | 53.3 / 28 | 93.3 / 79 | 93.3 / 79 |
| cross-file (15) | 80.0 / 78 | 100 / 86 | 100 / 89 |
| **overall** | 78.3 / 69 | **98.3 / 89** | **98.3 / 90** |

Run 1 is the clean held-out result. Run 2 was measured after one change
(below), so it is reported but is not a clean held-out number.

The earlier 30-question held-out set (requests, axios) went 87% → 83% on
run 1. Its two new misses were test and type-definition files, which led to the
fix below; after it, 90% (that set is no longer clean either, since its
failures were inspected). The original 100-question benchmark: 91% → 94% top-3,
80% → 86% top-1.

**The fix:** the keyword ranker already ranks tests (×0.4) and docs (×0.5)
below source, but vector results did not, so after fusion test files crept
into the top 3. Vector results now get the same category factors. Effect on the
tuned set: 95.8 → 96.4 Hit@3, 87.6 → 89.8 MRR.

## Decisions

| Experiment | Kept? | Why |
|---|---|---|
| B vector only | no | Better than A on dependency questions, worse on conceptual and cross-file recall. |
| C keyword + vector (RRF) | **yes, default for conceptual, cross-file and exact** | +4.8 Hit@3 overall, every category ≥ A, ~50 ms. Missed the planned "+3 on conceptual" (+1.0 alone, +2.1 in the final router). |
| D + reranker | no (available as `mode=D`) | +2.3 Hit@3 over C, but p95 1.9 s (10 candidates) / 2.8 s (20) fails the ≤ 1.5 s target, and it needed 5-8 GB of GPU memory until batching and cache clearing were fixed (now 1.2 GB). |
| E + graph expansion | no (available as `mode=E`) | No gain over C on cross-file (95 vs 95 Hit@3; recall 74 vs 78) at 2.3 s. |
| auto router | **yes, the default (`REPOMIND_SEARCH_MODE=auto`)** | Dependency questions go straight to the call graph (54 → 96% Hit@3); everything else to C. Its rules classify 164/168 tuned questions correctly; the 4 misses still land on C. |
| Embedding model | **Qwen3-Embedding-0.6B** | Tied with Jina-code-v2 on C (92.9 Hit@3 both; Jina +1 MRR and better on conceptual, Qwen better on cross-file and dependency). Jina needs transformers < 5 and runs code downloaded from its model repo, and that old transformers cannot run the Qwen3 reranker. |

## Resources (measured on the M5)

| | |
|---|---|
| Indexing speed (Qwen3) | 12-25 code units/s: flask 1,608 units in 109 s, gson 4,685 in 6.7 min, click 2,133 in 100 s |
| Query latency | embedder 24 ms per query; router p95 38 ms warm; the first query per repo loads its vectors (~1-2 s) |
| GPU memory | embedder 1.2 GB (2.3 GB while indexing); reranker 1.2 GB after the fix (was 5.3-8.4 GB) |
| Backend process | ~1 GB resident with the embedder loaded; models are released after 10 idle minutes |
| Disk | Python 3.11 env 1.2 GB, models 2.2 GB (Jina removed), embedding cache 51 MB and source cache 14 MB for the 8 benchmark repos |

## Limits and next steps

* Indexing a 45k-unit repository would take ~50 min in the background (keyword
  search works meanwhile). Half-precision weights or an ONNX/MLX runtime are the
  next things to try.
* Neo4j 5.26's vector index cannot filter by analysis, so similarity is
  computed in memory per repository; fine up to tens of thousands of units.
* The reranker is the clearest quality lever (+2.3 Hit@3) once latency allows,
  e.g. as an opt-in "deep search" on a faster machine.
