#!/usr/bin/env python3
"""
Semantic Search Accuracy & Intent Benchmark
=============================================
Evaluates the hybrid semantic search engine against a deterministic set of
natural-language queries categorized by software engineering intent.

Intent Categories:
- STORAGE (saving checkpoints, persisting weights)
- LOADING (restoring checkpoints, deserialization)
- DOWNLOAD (fetching pretrained files from URLs)
- DEFINITION (model/class architecture)
- AUTHENTICATION (login, credentials, token verification)
- DATABASE (connection pool, queries, persistence)
- ROUTING (API endpoints, request handlers)
- TESTING (test suites, mock fixtures)
- OOP & CALCULATION (inheritance, method dispatch, math functions)

Measures:
- Top-1 Accuracy
- Top-3 Recall
- Top-5 Recall
- Mean Reciprocal Rank (MRR)
- Average Latency (ms)
- P95 Latency (ms)

Runs fully offline — zero external embedding API or network dependencies.

Usage:
    cd backend && ./venv/bin/python test_semantic_benchmark.py
"""

from __future__ import annotations

import sys
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core.path_utils import normalize_relative_path
from app.services.parser_service import ParserService
from app.services.semantic_search_service import (
    SemanticSearchService,
    SearchResult,
)


# ---------------------------------------------------------------------------
# In-Memory Candidate Store (Offline Neo4j Simulation)
# ---------------------------------------------------------------------------

class InMemorySearchClient:
    """Mock Neo4j client backed by in-memory candidate lists."""

    def __init__(self) -> None:
        self._candidates: List[Dict[str, Any]] = []

    def index(self, candidates: List[Dict[str, Any]]) -> None:
        self._candidates.extend(candidates)

    def run_query(self, query: str, params: Optional[Dict] = None) -> List[Dict]:
        params = params or {}
        analysis_id = params.get("analysis_id", "")
        tok_values = [v for k, v in params.items() if k.startswith("tok_") and isinstance(v, str)]

        q_lower = query.lower()
        result_type = None
        if "fn:function" in q_lower or "fn.name" in q_lower:
            result_type = "function"
        elif "c:class" in q_lower or "c.name" in q_lower:
            result_type = "class"
        elif "f:file" in q_lower or "f.rel_path" in q_lower:
            result_type = "file"
        elif "im:import" in q_lower or "im.module" in q_lower:
            result_type = "import"

        rows = []
        for cand in self._candidates:
            if analysis_id and cand.get("analysis_id") != analysis_id:
                continue
            if result_type and cand.get("type") != result_type:
                continue

            text_fields = " ".join([
                cand.get("name", ""),
                cand.get("filePath", ""),
                cand.get("docstring", ""),
                cand.get("bodySnippet", ""),
                cand.get("paramsStr", ""),
                cand.get("methods_str", ""),
            ]).lower()

            matched = not tok_values
            if not matched:
                for tok in tok_values:
                    if tok in text_fields:
                        matched = True
                        break
                    if len(tok) >= 3 and any(t in tok or tok in t for t in re.findall(r'[a-z0-9]+', text_fields) if len(t) >= 3):
                        matched = True
                        break

            if matched:
                rows.append({
                    "id": cand.get("id", ""),
                    "name": cand.get("name", ""),
                    "filePath": cand.get("filePath", ""),
                    "lineStart": cand.get("lineStart"),
                    "lineEnd": cand.get("lineEnd"),
                    "docstring": cand.get("docstring", ""),
                    "bodySnippet": cand.get("bodySnippet", ""),
                    "classname": cand.get("classname", ""),
                    "paramsStr": cand.get("paramsStr", ""),
                })
        return rows

    def test_connection(self) -> bool:
        return True


# ---------------------------------------------------------------------------
# Index Builder
# ---------------------------------------------------------------------------

def build_index(analysis_id: str, repo_path: str) -> Tuple[InMemorySearchClient, Dict]:
    parser = ParserService()
    parsed = parser.scan_repository(repo_path)
    folder_name = os.path.basename(repo_path)

    client = InMemorySearchClient()
    candidates = []

    for func in parsed.get("functions", []):
        params_str = " ".join(func.get("params", []) or [])
        body_snippet = func.get("body_snippet") or ""
        docstring = func.get("docstring") or ""
        file_rel = func.get("file", "") or func.get("rel_file", "")
        file_path = normalize_relative_path(f"{folder_name}/{file_rel}" if not file_rel.startswith(folder_name) else file_rel)
        func_id = f"func:{analysis_id}:{file_path}:{func.get('name','')}"
        candidates.append({
            "id": func_id,
            "analysis_id": analysis_id,
            "type": "function",
            "name": func.get("name", ""),
            "filePath": file_path,
            "lineStart": func.get("line"),
            "lineEnd": func.get("end_line"),
            "docstring": docstring,
            "bodySnippet": body_snippet,
            "classname": func.get("classname", "") or "",
            "paramsStr": params_str,
            "methods_str": "",
        })

    for cls in parsed.get("classes", []):
        methods = cls.get("methods", []) or []
        methods_str = " ".join(methods)
        docstring = cls.get("docstring") or ""
        file_rel = cls.get("file", "") or cls.get("rel_file", "")
        file_path = normalize_relative_path(f"{folder_name}/{file_rel}" if not file_rel.startswith(folder_name) else file_rel)
        cls_id = f"class:{analysis_id}:{file_path}:{cls.get('name','')}"
        candidates.append({
            "id": cls_id,
            "analysis_id": analysis_id,
            "type": "class",
            "name": cls.get("name", ""),
            "filePath": file_path,
            "lineStart": cls.get("line"),
            "lineEnd": cls.get("end_line"),
            "docstring": docstring,
            "bodySnippet": "",
            "classname": "",
            "paramsStr": "",
            "methods_str": methods_str,
        })

    for file_info in parsed.get("files", []):
        rel = file_info.get("rel_path", file_info.get("path", ""))
        file_path = normalize_relative_path(f"{folder_name}/{rel}" if not rel.startswith(folder_name) else rel)
        file_id = f"file:{analysis_id}:{file_path}"
        candidates.append({
            "id": file_id,
            "analysis_id": analysis_id,
            "type": "file",
            "name": file_path,
            "filePath": file_path,
            "lineStart": None,
            "lineEnd": None,
            "docstring": "",
            "bodySnippet": "",
            "classname": "",
            "paramsStr": "",
            "methods_str": "",
        })

    for imp in parsed.get("imports", []):
        file_rel = imp.get("file", "")
        file_path = normalize_relative_path(f"{folder_name}/{file_rel}" if not file_rel.startswith(folder_name) else file_rel)
        imp_id = f"import:{analysis_id}:{file_path}:{imp.get('module','')}"
        candidates.append({
            "id": imp_id,
            "analysis_id": analysis_id,
            "type": "import",
            "name": imp.get("module", ""),
            "filePath": file_path,
            "lineStart": imp.get("line"),
            "lineEnd": None,
            "docstring": "",
            "bodySnippet": " ".join(imp.get("names", []) or []),
            "classname": "",
            "paramsStr": "",
            "methods_str": "",
        })

    client.index(candidates)
    return client, parsed


# ---------------------------------------------------------------------------
# Benchmark Queries Partitioned by Intent
# ---------------------------------------------------------------------------

BENCHMARK_REPO = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..", "repo-benchmark", "python"
)

CATEGORIZED_BENCHMARK_QUERIES: List[Dict[str, Any]] = [
    # ── 1. STORAGE INTENT ──────────────────────────────────────────────
    {
        "category": "STORAGE",
        "query": "which file stores the model's weights",
        "expected_names": ["save_checkpoint", "save_model_weights", "save", "save_weights"],
        "expected_files": ["models/checkpoint_manager.py", "checkpoint_manager.py", "storage.py", "models.py"],
        "label": "storage/model_weights",
    },
    {
        "category": "STORAGE",
        "query": "where does the model save its checkpoint?",
        "expected_names": ["save_checkpoint", "save", "checkpoint"],
        "expected_files": ["checkpoint_manager.py", "storage.py", "models.py"],
        "label": "storage/checkpoint_save",
    },
    {
        "category": "STORAGE",
        "query": "where are weights persisted to disk?",
        "expected_names": ["save_checkpoint", "persist", "save"],
        "expected_files": ["checkpoint_manager.py", "storage.py"],
        "label": "storage/weights_persisted",
    },

    # ── 2. LOADING INTENT ──────────────────────────────────────────────
    {
        "category": "LOADING",
        "query": "where are model weights loaded?",
        "expected_names": ["load_checkpoint", "load_model", "load_weights", "load"],
        "expected_files": ["models/model_loader.py", "model_loader.py", "models.py"],
        "label": "loading/weights_loaded",
    },
    {
        "category": "LOADING",
        "query": "where is the checkpoint restored?",
        "expected_names": ["load_checkpoint", "restore", "load_weights"],
        "expected_files": ["model_loader.py", "models.py"],
        "label": "loading/checkpoint_restore",
    },
    {
        "category": "LOADING",
        "query": "where does the model load pretrained parameters?",
        "expected_names": ["load_pretrained_weights", "load_checkpoint", "from_pretrained"],
        "expected_files": ["model_loader.py", "models.py"],
        "label": "loading/pretrained_params",
    },

    # ── 3. DOWNLOAD INTENT ─────────────────────────────────────────────
    {
        "category": "DOWNLOAD",
        "query": "where are pretrained weights downloaded?",
        "expected_names": ["download_pretrained_weights", "download_file", "download_weights", "download"],
        "expected_files": ["utils/downloader.py", "downloader.py", "download.py"],
        "label": "download/pretrained_weights",
    },
    {
        "category": "DOWNLOAD",
        "query": "where does the repository fetch model files from URL?",
        "expected_names": ["download_file", "download_pretrained_weights", "fetch"],
        "expected_files": ["downloader.py", "download.py"],
        "label": "download/fetch_model_files",
    },

    # ── 4. DEFINITION INTENT ───────────────────────────────────────────
    {
        "category": "DEFINITION",
        "query": "where is the model architecture defined?",
        "expected_names": ["VisionTransformer", "Parent", "Child", "Animal", "Dog"],
        "expected_files": ["models/architecture.py", "base.py", "derived.py", "models.py"],
        "label": "definition/model_architecture",
    },
    {
        "category": "DEFINITION",
        "query": "where is the main model class defined?",
        "expected_names": ["VisionTransformer", "Parent", "Child", "Animal"],
        "expected_files": ["architecture.py", "base.py", "models.py"],
        "label": "definition/main_model_class",
    },

    # ── 5. AUTHENTICATION INTENT ───────────────────────────────────────
    {
        "category": "AUTH",
        "query": "where is authentication handled?",
        "expected_names": ["authenticate_user", "verify_token", "login"],
        "expected_files": ["auth/service.py", "auth.py", "service.py"],
        "label": "auth/user_authentication",
    },

    # ── 6. DATABASE INTENT ─────────────────────────────────────────────
    {
        "category": "DATABASE",
        "query": "where is database connection configured?",
        "expected_names": ["get_db_connection", "connect", "DatabaseClient"],
        "expected_files": ["db/connection.py", "connection.py", "db.py"],
        "label": "database/connection_pool",
    },

    # ── 7. ROUTING INTENT ──────────────────────────────────────────────
    {
        "category": "ROUTING",
        "query": "where are API endpoints defined?",
        "expected_names": ["get_items", "create_item", "router", "route"],
        "expected_files": ["api/routes.py", "routes.py", "app.py", "main.py"],
        "label": "routing/api_endpoints",
    },

    # ── 8. TESTING INTENT ──────────────────────────────────────────────
    {
        "category": "TESTING",
        "query": "where are integration tests for search?",
        "expected_names": ["test_search_end_to_end", "test_all_benchmarks_correctness"],
        "expected_files": ["tests/test_search.py", "test_regression.py", "test_semantic_search.py"],
        "label": "testing/integration_tests",
    },

    # ── 9. CALCULATION & OOP INTENT (From Benchmark Repos) ─────────────
    {
        "category": "CALCULATION",
        "query": "where is the quadratic calculation function?",
        "expected_names": ["quad"],
        "expected_files": ["calls/math_utils.py", "math_utils.py"],
        "label": "calc/quad",
    },
    {
        "category": "CALCULATION",
        "query": "which function doubles its input?",
        "expected_names": ["double"],
        "expected_files": ["calls/math_utils.py", "math_utils.py"],
        "label": "calc/double",
    },
    {
        "category": "OOP",
        "query": "where is the Parent class defined?",
        "expected_names": ["Parent"],
        "expected_files": ["advanced_oop/base.py", "base.py"],
        "label": "oop/parent_class",
    },
    {
        "category": "OOP",
        "query": "which function is a static method?",
        "expected_names": ["static_method"],
        "expected_files": ["advanced_oop/base.py", "base.py"],
        "label": "oop/static_method",
    },
    {
        "category": "OOP",
        "query": "which function wraps another function?",
        "expected_names": ["wrapper", "my_decorator"],
        "expected_files": ["advanced_oop/base.py", "base.py"],
        "label": "oop/decorator_wrapper",
    },
    {
        "category": "OOP",
        "query": "find class method that creates instances",
        "expected_names": ["class_method", "create"],
        "expected_files": ["advanced_oop/base.py", "base.py", "factories.py"],
        "label": "oop/class_method_factory",
    },
]


# ---------------------------------------------------------------------------
# Synthetic Benchmark Fixtures (Storage, Loading, Download, Auth, DB, Routes)
# ---------------------------------------------------------------------------

SYNTHETIC_BENCHMARK_FIXTURES: List[Dict[str, Any]] = [
    # Storage fixture
    {
        "id": "func:bench-synthetic:models/checkpoint_manager.py:save_checkpoint",
        "analysis_id": "bench-all",
        "type": "function",
        "name": "save_checkpoint",
        "filePath": "models/checkpoint_manager.py",
        "lineStart": 45,
        "lineEnd": 60,
        "docstring": "Save model weights and optimizer state to disk checkpoint.",
        "bodySnippet": "torch.save(model.state_dict(), checkpoint_path)\nlogger.info('Checkpoint saved')",
        "classname": "CheckpointManager",
        "paramsStr": "model, optimizer, epoch, checkpoint_path",
    },
    # Loading fixture
    {
        "id": "func:bench-synthetic:models/model_loader.py:load_checkpoint",
        "analysis_id": "bench-all",
        "type": "function",
        "name": "load_checkpoint",
        "filePath": "models/model_loader.py",
        "lineStart": 20,
        "lineEnd": 38,
        "docstring": "Load model weights and restore state_dict from checkpoint file.",
        "bodySnippet": "checkpoint = torch.load(checkpoint_path)\nmodel.load_state_dict(checkpoint['state_dict'])",
        "classname": "ModelLoader",
        "paramsStr": "model, checkpoint_path",
    },
    # Download fixture
    {
        "id": "func:bench-synthetic:utils/downloader.py:download_pretrained_weights",
        "analysis_id": "bench-all",
        "type": "function",
        "name": "download_pretrained_weights",
        "filePath": "utils/downloader.py",
        "lineStart": 15,
        "lineEnd": 35,
        "docstring": "Download pretrained model weights from remote HuggingFace / S3 URL.",
        "bodySnippet": "response = requests.get(url, stream=True)\nwith open(dest_path, 'wb') as f: f.write(response.content)",
        "classname": "",
        "paramsStr": "url, dest_path",
    },
    # Definition fixture
    {
        "id": "class:bench-synthetic:models/architecture.py:VisionTransformer",
        "analysis_id": "bench-all",
        "type": "class",
        "name": "VisionTransformer",
        "filePath": "models/architecture.py",
        "lineStart": 10,
        "lineEnd": 85,
        "docstring": "Defines the core Vision Transformer model architecture with multi-head attention.",
        "bodySnippet": "class VisionTransformer(nn.Module):\n    def __init__(self, num_classes=1000):\n        super().__init__()",
        "classname": "",
        "paramsStr": "",
        "methods_str": "__init__ forward extract_features",
    },
    # Auth fixture
    {
        "id": "func:bench-synthetic:auth/service.py:authenticate_user",
        "analysis_id": "bench-all",
        "type": "function",
        "name": "authenticate_user",
        "filePath": "auth/service.py",
        "lineStart": 22,
        "lineEnd": 40,
        "docstring": "Authenticate user credentials and verify JWT access token.",
        "bodySnippet": "payload = jwt.decode(token, SECRET_KEY, algorithms=['HS256'])\nreturn payload['user_id']",
        "classname": "AuthService",
        "paramsStr": "username, password, token",
    },
    # Database fixture
    {
        "id": "func:bench-synthetic:db/connection.py:get_db_connection",
        "analysis_id": "bench-all",
        "type": "function",
        "name": "get_db_connection",
        "filePath": "db/connection.py",
        "lineStart": 10,
        "lineEnd": 25,
        "docstring": "Initialize database connection pool and acquire session.",
        "bodySnippet": "engine = create_engine(DATABASE_URL)\nreturn SessionLocal()",
        "classname": "",
        "paramsStr": "",
    },
    # Routes fixture
    {
        "id": "func:bench-synthetic:api/routes.py:get_items",
        "analysis_id": "bench-all",
        "type": "function",
        "name": "get_items",
        "filePath": "api/routes.py",
        "lineStart": 50,
        "lineEnd": 65,
        "docstring": "API route handler for retrieving item resources.",
        "bodySnippet": "@router.get('/items')\ndef get_items(limit: int = 10):\n    return db.query(Item).limit(limit).all()",
        "classname": "",
        "paramsStr": "limit",
    },
    # Testing fixture
    {
        "id": "func:bench-synthetic:tests/test_search.py:test_search_end_to_end",
        "analysis_id": "bench-all",
        "type": "function",
        "name": "test_search_end_to_end",
        "filePath": "tests/test_search.py",
        "lineStart": 15,
        "lineEnd": 30,
        "docstring": "Integration test for search query execution.",
        "bodySnippet": "def test_search_end_to_end():\n    res = client.get('/search?q=model')\n    assert res.status_code == 200",
        "classname": "",
        "paramsStr": "",
    },
]


# ---------------------------------------------------------------------------
# Benchmark Runner
# ---------------------------------------------------------------------------

def run_benchmark() -> Dict[str, Any]:
    print("=" * 80)
    print("RepoMind – Intent-Aware Semantic Search Benchmark")
    print("=" * 80)

    combined_client = InMemorySearchClient()
    bench_base = BENCHMARK_REPO

    if os.path.isdir(bench_base):
        print(f"Indexing benchmark repositories from: {bench_base}")
        for sub in sorted(os.listdir(bench_base)):
            sub_path = os.path.join(bench_base, sub)
            if not os.path.isdir(sub_path):
                continue
            client, parsed = build_index("bench-all", sub_path)
            combined_client.index(client._candidates)

    # Index synthetic fixtures for realistic intent validation
    combined_client.index(SYNTHETIC_BENCHMARK_FIXTURES)
    total_candidates = len(combined_client._candidates)
    print(f"Total candidates in benchmark index: {total_candidates}")

    svc = SemanticSearchService(combined_client)

    top1_total = top3_total = top5_total = 0
    reciprocal_ranks: List[float] = []
    latencies: List[float] = []
    category_stats: Dict[str, Dict[str, int]] = {}

    print("\n" + "-" * 80)
    print(f"{'Category':<14} | {'Label':<28} | {'Top1':<5} {'Top3':<5} {'Top5':<5} | {'Latency':<7} | {'MRR':<5}")
    print("-" * 80)

    for q_spec in CATEGORIZED_BENCHMARK_QUERIES:
        cat = q_spec["category"]
        query = q_spec["query"]
        expected_names = [n.lower() for n in q_spec.get("expected_names", [])]
        expected_files = [f.lower() for f in q_spec.get("expected_files", [])]
        label = q_spec["label"]

        if cat not in category_stats:
            category_stats[cat] = {"total": 0, "top1": 0, "top3": 0, "top5": 0}
        category_stats[cat]["total"] += 1

        t0 = time.perf_counter()
        res = svc.search("bench-all", query, top_k=10)
        dur_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(dur_ms)

        results = res.get("results", [])

        # Check ranking position
        rank = 0
        for idx, r in enumerate(results, start=1):
            r_name = r.get("name", "").lower()
            r_path = r.get("filePath", "").lower()
            if any(en == r_name or en in r_name for en in expected_names) or any(ef in r_path for ef in expected_files):
                rank = idx
                break

        rr = 1.0 / rank if rank > 0 else 0.0
        reciprocal_ranks.append(rr)

        top1 = rank == 1
        top3 = 1 <= rank <= 3
        top5 = 1 <= rank <= 5

        if top1:
            top1_total += 1
            category_stats[cat]["top1"] += 1
        if top3:
            top3_total += 1
            category_stats[cat]["top3"] += 1
        if top5:
            top5_total += 1
            category_stats[cat]["top5"] += 1

        top1_s = "✓" if top1 else " "
        top3_s = "✓" if top3 else " "
        top5_s = "✓" if top5 else " "

        print(f"{cat:<14} | {label:<28} | [{top1_s}]   [{top3_s}]   [{top5_s}]  | {dur_ms:5.1f}ms | {rr:4.2f}")

    n_queries = len(CATEGORIZED_BENCHMARK_QUERIES)
    top1_acc = (top1_total / n_queries) * 100.0
    top3_rec = (top3_total / n_queries) * 100.0
    top5_rec = (top5_total / n_queries) * 100.0
    mrr = sum(reciprocal_ranks) / n_queries
    avg_lat = sum(latencies) / n_queries
    sorted_lat = sorted(latencies)
    p95_lat = sorted_lat[int(len(sorted_lat) * 0.95)] if sorted_lat else 0.0

    print("\n" + "=" * 80)
    print("CATEGORICAL BREAKDOWN")
    print("=" * 80)
    for cat, s in category_stats.items():
        print(f"  {cat:<14}: Top-1 {s['top1']}/{s['total']} ({(s['top1']/s['total'])*100:4.1f}%) | Top-3 {s['top3']}/{s['total']} | Top-5 {s['top5']}/{s['total']}")

    print("\n" + "=" * 80)
    print("EMPIRICAL BENCHMARK SUMMARY")
    print("=" * 80)
    print(f"Total Evaluated Queries : {n_queries}")
    print(f"Top-1 Accuracy          : {top1_acc:.1f}% ({top1_total}/{n_queries})")
    print(f"Top-3 Recall            : {top3_rec:.1f}% ({top3_total}/{n_queries})")
    print(f"Top-5 Recall            : {top5_rec:.1f}% ({top5_total}/{n_queries})")
    print(f"Mean Reciprocal Rank    : {mrr:.3f}")
    print(f"Average Search Latency  : {avg_lat:.2f} ms")
    print(f"P95 Search Latency      : {p95_lat:.2f} ms")
    print("=" * 80)

    return {
        "n_queries": n_queries,
        "top1_accuracy": top1_acc,
        "top3_recall": top3_rec,
        "top5_recall": top5_rec,
        "mrr": mrr,
        "avg_latency_ms": avg_lat,
        "p95_latency_ms": p95_lat,
    }


if __name__ == "__main__":
    metrics = run_benchmark()
    if metrics["top5_recall"] < 80.0:
        print(f"\nWARNING: Top-5 recall {metrics['top5_recall']:.1f}% is below 80% threshold.")
        sys.exit(1)
