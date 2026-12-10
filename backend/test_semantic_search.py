#!/usr/bin/env python3
"""
Semantic Search Unit Tests
===========================
Tests SemanticSearchService, intent classification, evidence extraction,
path normalization, hybrid ranking, repository isolation, and error handling.

All tests run without a live Neo4j connection by mocking the client.

Run:
    cd backend && ./venv/bin/python -m pytest test_semantic_search.py -v
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import unittest
from unittest.mock import MagicMock, patch

from app.core.path_utils import normalize_relative_path
from app.services.semantic_search_service import (
    SemanticSearchService,
    SearchIntent,
    classify_query_intent,
    extract_code_evidence,
    _tokenize,
    _stem,
    _score_and_explain_candidate,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_client(fn_rows=None, cls_rows=None, file_rows=None, imp_rows=None):
    """Build a mock Neo4j client that returns preset rows for each query."""
    client = MagicMock()

    def run_query(query, params=None):
        q = query.lower()
        if "fn:function" in q or ":function" in q:
            return fn_rows or []
        elif "c:class" in q or ":class" in q:
            return cls_rows or []
        elif "f:file" in q or ":file" in q:
            return file_rows or []
        elif "im:import" in q or ":import" in q:
            return imp_rows or []
        return []

    client.run_query.side_effect = run_query
    client.test_connection.return_value = True
    return client


def _make_fn(id, name, file_path, line=1, end_line=None, docstring="", body="", classname=""):
    return {
        "id": id, "name": name, "filePath": file_path,
        "lineStart": line, "lineEnd": end_line, "docstring": docstring,
        "bodySnippet": body, "classname": classname, "paramsStr": "",
        "type": "function", "snippet": docstring or body,
    }


def _make_cls(id, name, file_path, line=1, end_line=None, docstring="", methods_str=""):
    return {
        "id": id, "name": name, "filePath": file_path,
        "lineStart": line, "lineEnd": end_line, "docstring": docstring,
        "bodySnippet": methods_str, "classname": "", "paramsStr": "",
        "type": "class", "snippet": docstring,
    }


def _make_file(id, name, file_path, docstring=""):
    return {
        "id": id, "name": name, "filePath": file_path,
        "lineStart": None, "lineEnd": None, "docstring": docstring,
        "bodySnippet": "", "classname": "", "paramsStr": "",
        "type": "file", "snippet": docstring,
    }


# ---------------------------------------------------------------------------
# Path Normalization Tests
# ---------------------------------------------------------------------------

class TestPathNormalization(unittest.TestCase):

    def test_strip_var_folders(self):
        raw = "/var/folders/3d/yv6kczc13sd4q6w4yflt4g7r0000gn/T/tmp12345/repo/src/models/weights.py"
        norm = normalize_relative_path(raw)
        self.assertEqual(norm, "src/models/weights.py")

    def test_strip_private_var_folders(self):
        raw = "/private/var/folders/xx/yy/T/tmp999/repo/app/core/download.py"
        norm = normalize_relative_path(raw)
        self.assertEqual(norm, "app/core/download.py")

    def test_strip_tmp(self):
        raw = "/tmp/repo_xyz/src/utils/helpers.py"
        norm = normalize_relative_path(raw)
        self.assertEqual(norm, "src/utils/helpers.py")

    def test_clean_relative_path_unchanged(self):
        raw = "src/models/weights.py"
        norm = normalize_relative_path(raw)
        self.assertEqual(norm, "src/models/weights.py")

    def test_windows_backslashes_converted(self):
        raw = "src\\models\\weights.py"
        norm = normalize_relative_path(raw)
        self.assertEqual(norm, "src/models/weights.py")

    def test_search_results_never_contain_temporary_paths(self):
        """Regression test: ensure SemanticSearchService always returns clean relative paths."""
        temp_path = "/var/folders/ab/cd/T/tmpxyz/repo/src/core/weights.py"
        fn_rows = [_make_fn("fn:1", "save_weights", temp_path, 10, 25, docstring="save model weights")]
        client = _make_client(fn_rows=fn_rows)
        svc = SemanticSearchService(client)

        result = svc.search("analysis-1", "where are weights stored")
        self.assertGreater(len(result["results"]), 0)
        res_path = result["results"][0]["filePath"]
        self.assertNotIn("/var/folders", res_path)
        self.assertNotIn("/tmp", res_path)
        self.assertEqual(res_path, "src/core/weights.py")


# ---------------------------------------------------------------------------
# Intent Classification Tests
# ---------------------------------------------------------------------------

class TestIntentClassification(unittest.TestCase):

    def test_storage_intent(self):
        analysis = classify_query_intent("which file stores the model's weights")
        self.assertEqual(analysis.intent, SearchIntent.LOCATE_STORAGE)
        self.assertIn("weights", analysis.concept_terms)

    def test_loading_intent(self):
        analysis = classify_query_intent("where are model weights loaded?")
        self.assertEqual(analysis.intent, SearchIntent.LOCATE_LOADING)

    def test_download_intent(self):
        analysis = classify_query_intent("where are pretrained weights downloaded?")
        self.assertEqual(analysis.intent, SearchIntent.LOCATE_DOWNLOAD)

    def test_definition_intent(self):
        analysis = classify_query_intent("where is the model architecture defined?")
        self.assertEqual(analysis.intent, SearchIntent.LOCATE_DEFINITION)

    def test_route_intent(self):
        analysis = classify_query_intent("where are the API routes defined?")
        self.assertEqual(analysis.intent, SearchIntent.LOCATE_ROUTE)

    def test_auth_intent(self):
        analysis = classify_query_intent("where is authentication handled?")
        self.assertEqual(analysis.intent, SearchIntent.LOCATE_AUTHENTICATION)

    def test_database_intent(self):
        analysis = classify_query_intent("where is the database connection configured?")
        self.assertEqual(analysis.intent, SearchIntent.LOCATE_DATABASE)

    def test_testing_intent(self):
        analysis = classify_query_intent("where are integration tests for search?")
        self.assertEqual(analysis.intent, SearchIntent.LOCATE_TESTS)


# ---------------------------------------------------------------------------
# Evidence Extraction & Disambiguation Tests
# ---------------------------------------------------------------------------

class TestEvidenceAndDisambiguation(unittest.TestCase):

    def test_storage_evidence_outranks_loading_and_download(self):
        """Query: 'which file stores the model's weights'
        Candidate 1: torch.save(model.state_dict(), ...) (storage)
        Candidate 2: torch.load(...) (loading)
        Candidate 3: download_file(...) (download)
        """
        analysis = classify_query_intent("which file stores the model's weights")
        self.assertEqual(analysis.intent, SearchIntent.LOCATE_STORAGE)

        score_save, reason_save = _score_and_explain_candidate(
            analysis, name="save_checkpoint", entity_type="function",
            file_path="src/model/store.py", classname="",
            docstring="Save model weights to disk checkpoint",
            body_snippet="torch.save(model.state_dict(), checkpoint_path)",
            params_str="model, checkpoint_path",
        )

        score_load, reason_load = _score_and_explain_candidate(
            analysis, name="load_checkpoint", entity_type="function",
            file_path="src/model/loader.py", classname="",
            docstring="Load model weights from checkpoint",
            body_snippet="model.load_state_dict(torch.load(checkpoint_path))",
            params_str="checkpoint_path",
        )

        score_down, reason_down = _score_and_explain_candidate(
            analysis, name="download_weights", entity_type="function",
            file_path="src/utils/download.py", classname="",
            docstring="Download pretrained weights from URL",
            body_snippet="requests.get(url, stream=True)",
            params_str="url",
        )

        # Storage candidate must decisively outrank loading and downloading
        self.assertGreater(score_save, score_load)
        self.assertGreater(score_save, score_down)
        self.assertIn("storage", reason_save.lower())

    def test_loading_evidence_outranks_storage_and_download(self):
        """Query: 'where are model weights loaded?'"""
        analysis = classify_query_intent("where are model weights loaded?")
        self.assertEqual(analysis.intent, SearchIntent.LOCATE_LOADING)

        score_save, _ = _score_and_explain_candidate(
            analysis, name="save_weights", entity_type="function",
            file_path="src/model/store.py", classname="",
            docstring="Save model weights", body_snippet="torch.save(model.state_dict(), path)",
            params_str="",
        )

        score_load, reason_load = _score_and_explain_candidate(
            analysis, name="load_weights", entity_type="function",
            file_path="src/model/loader.py", classname="",
            docstring="Restore model parameters", body_snippet="torch.load(path)",
            params_str="",
        )

        self.assertGreater(score_load, score_save)
        self.assertIn("load", reason_load.lower())

    def test_download_evidence_outranks_storage_and_load(self):
        """Query: 'where are pretrained weights downloaded?'"""
        analysis = classify_query_intent("where are pretrained weights downloaded?")
        self.assertEqual(analysis.intent, SearchIntent.LOCATE_DOWNLOAD)

        score_down, reason_down = _score_and_explain_candidate(
            analysis, name="download_model", entity_type="function",
            file_path="src/utils/download.py", classname="",
            docstring="Download weights", body_snippet="urllib.request.urlretrieve(url, path)",
            params_str="",
        )

        score_load, _ = _score_and_explain_candidate(
            analysis, name="load_model", entity_type="function",
            file_path="src/model/loader.py", classname="",
            docstring="Load model", body_snippet="torch.load(path)",
            params_str="",
        )

        self.assertGreater(score_down, score_load)
        self.assertIn("download", reason_down.lower())


# ---------------------------------------------------------------------------
# SemanticSearchService Integration Tests (Mocked Neo4j)
# ---------------------------------------------------------------------------

class TestSemanticSearchService(unittest.TestCase):

    def _svc(self, fn=None, cls=None, files=None, imp=None):
        client = _make_client(fn, cls, files, imp)
        return SemanticSearchService(client)

    def test_empty_query_returns_empty_results(self):
        svc = self._svc()
        result = svc.search("analysis-123", "")
        self.assertEqual(result["results"], [])
        self.assertIsNone(result["error"])

    def test_whitespace_query_returns_empty_results(self):
        svc = self._svc()
        result = svc.search("analysis-123", "   ")
        self.assertEqual(result["results"], [])

    def test_returns_results_for_valid_query(self):
        fn_rows = [_make_fn("fn:a1:auth.py:authenticate", "authenticate",
                             "auth.py", 5, docstring="Authenticates user")]
        svc = self._svc(fn=fn_rows)
        result = svc.search("analysis-a1", "authentication")
        self.assertGreater(len(result["results"]), 0)
        self.assertEqual(result["results"][0]["name"], "authenticate")
        self.assertEqual(result["source"], "neo4j")

    def test_top_k_limits_results(self):
        fn_rows = [
            _make_fn(f"fn:a:{i}", f"func_{i}", f"file_{i}.py", i)
            for i in range(20)
        ]
        svc = self._svc(fn=fn_rows)
        result = svc.search("analysis-a", "function", top_k=5)
        self.assertLessEqual(len(result["results"]), 5)

    def test_result_contract_fields_present(self):
        fn_rows = [_make_fn("fn:a1:auth.py:login", "login", "auth.py", 10, end_line=25,
                             docstring="Login handler")]
        svc = self._svc(fn=fn_rows)
        result = svc.search("analysis-a1", "login authentication")
        self.assertGreater(len(result["results"]), 0)
        r = result["results"][0]
        for field in ("id", "name", "type", "filePath", "score", "reason", "lineStart", "lineEnd", "snippet", "metadata"):
            self.assertIn(field, r, f"Missing field: {field}")

    def test_no_crash_when_neo4j_raises(self):
        client = MagicMock()
        client.run_query.side_effect = RuntimeError("Neo4j unavailable")
        svc = SemanticSearchService(client)
        result = svc.search("analysis-a", "auth")
        self.assertEqual(result["results"], [])
        self.assertIsNotNone(result.get("error"))

    def test_deduplication_same_file(self):
        fn_rows = [
            _make_fn(f"fn:a:{i}", f"save_{i}", "models.py", i,
                     docstring="save method in database")
            for i in range(15)
        ]
        svc = self._svc(fn=fn_rows)
        result = svc.search("analysis-a", "save database")
        paths = [r["filePath"] for r in result["results"]]
        models_py_count = sum(1 for p in paths if "models.py" in p)
        self.assertLessEqual(models_py_count, 3)


# ---------------------------------------------------------------------------
# Repository Isolation Tests
# ---------------------------------------------------------------------------

class TestRepositoryIsolation(unittest.TestCase):

    def test_analysis_id_is_passed_to_queries(self):
        client = MagicMock()
        client.run_query.return_value = []

        svc = SemanticSearchService(client)
        svc.search("analysis-A", "authentication")

        for call_args in client.run_query.call_args_list:
            args, kwargs = call_args
            params = args[1] if len(args) > 1 else kwargs.get("parameters", {})
            if params:
                self.assertIn("analysis_id", params)
                self.assertEqual(params["analysis_id"], "analysis-A")

    def test_result_ids_do_not_cross_contaminate(self):
        def query_for_analysis(query, params=None):
            if not params:
                return []
            aid = params.get("analysis_id", "")
            q = query.lower()
            if "fn:function" in q or ":function" in q:
                if aid == "analysis-A":
                    return [_make_fn("fn:analysis-A:auth.py:login", "login",
                                     "auth.py", 1, docstring="login")]
                elif aid == "analysis-B":
                    return [_make_fn("fn:analysis-B:db.py:connect", "connect",
                                     "db.py", 1, docstring="database connect")]
            return []

        client = MagicMock()
        client.run_query.side_effect = query_for_analysis

        svc = SemanticSearchService(client)
        result_a = svc.search("analysis-A", "login")
        result_b = svc.search("analysis-B", "database connect")

        ids_a = {r["id"] for r in result_a["results"]}
        ids_b = {r["id"] for r in result_b["results"]}
        self.assertEqual(ids_a & ids_b, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
