from app.services.code_search_service import CodeSearchService, split_identifier, stem, tokens


class StubClient:
    def __init__(self, docs):
        self.docs = docs

    def run_query(self, query, params=None, **_):
        if "FILE_CONTAINS_FUNCTION" in query and "UNION ALL" in query and "'file' AS type" in query:
            return self.docs
        return []  # usage counts


def fn(id_, name, file, doc="", body="", category="source"):
    return {"id": id_, "type": "function", "name": name, "file": file, "line": 1, "end": 5,
            "category": category, "doc": doc, "body": body}


def test_split_identifier_handles_camel_snake_and_acronyms():
    assert split_identifier("subscribeWithSelector") == ["subscribe", "with", "selector"]
    assert split_identifier("get_debug_flag") == ["get", "debug", "flag"]
    assert split_identifier("JSONParser") == ["json", "parser"]


def test_stem_matches_word_forms():
    assert stem("writer") == stem("write") == stem("writes")
    assert stem("parser") == stem("parse") == stem("parsing")
    assert stem("cookies") == stem("cookie")


def test_tokens_drop_stop_words():
    assert tokens("how is the session cookie signed") == [stem("session"), stem("cookie"), stem("signed")]


def test_ranks_name_and_doc_matches_and_demotes_tests():
    docs = [
        fn("func:a:src/sessions.py:SessionInterface.get_signing_serializer", "get_signing_serializer",
           "src/sessions.py", doc="Return a serializer that signs the session cookie with the secret key."),
        fn("func:a:src/helpers.py:flash", "flash", "src/helpers.py", doc="Flash a message to the next request."),
        fn("func:a:tests/test_sessions.py:test_session_cookie", "test_session_cookie", "tests/test_sessions.py",
           category="test"),
    ]
    out = CodeSearchService(StubClient(docs)).search("a", "how is the session cookie signed", top_k=3)
    assert out["results"][0]["filePath"] == "src/sessions.py"
    assert out["results"][-1]["filePath"] == "tests/test_sessions.py"
    assert "Best match" in out["synthesis"]


def test_overloads_are_merged():
    docs = [fn("func:a:src/Gson.java:Gson.toJson#10", "toJson", "src/Gson.java", doc="Serialize to JSON."),
            fn("func:a:src/Gson.java:Gson.toJson#20", "toJson", "src/Gson.java", doc="Serialize to JSON.")]
    CodeSearchService._cache.clear()
    out = CodeSearchService(StubClient(docs)).search("b", "serialize to json")
    assert [r["name"] for r in out["results"]] == ["Gson.toJson"]
