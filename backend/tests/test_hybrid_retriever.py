from app.services.embedding_service import EmbeddingCache
from app.services.hybrid_retriever import HybridRetriever, _symbol, classify


def test_router_categories():
    assert classify("what calls `url_for`") == "dependency"
    assert classify("who uses getState()") == "dependency"
    assert classify("where is `get_debug_flag` defined") == "exact"
    assert classify("res.status") == "exact"
    assert classify("how does a request get from the server to a route handler") == "cross_file"
    assert classify("persist store to localStorage") == "conceptual"
    # a dependency phrase with no symbol in it is not a call-graph question
    assert classify("which modules use caching") != "dependency"


def test_symbol_extraction():
    assert _symbol("what calls `render_template_string`") == "render_template_string"
    assert _symbol("who calls res.status()") == "res.status"
    assert _symbol("what uses createJSONStorage") == "createJSONStorage"
    assert _symbol("what calls the thing") is None


def test_reciprocal_rank_fusion_rewards_agreement():
    a = [{"id": "x"}, {"id": "y"}, {"id": "z"}]
    b = [{"id": "y"}, {"id": "w"}]
    fused = HybridRetriever._rrf(a, b)
    assert [r["id"] for r in fused][:2] == ["y", "x"]   # y is in both lists
    assert fused[0]["score"] == 1.0


def test_embedding_cache_roundtrip(tmp_path):
    cache = EmbeddingCache(str(tmp_path / "e.sqlite"))
    cache.put_many("m", [("h1", b"\x01\x02"), ("h2", b"\x03")])
    assert cache.get_many("m", ["h1", "h2", "missing"]) == {"h1": b"\x01\x02", "h2": b"\x03"}
    assert cache.get_many("other-model", ["h1"]) == {}
