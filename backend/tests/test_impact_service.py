from app.services.impact_service import ImpactService


class StubClient:
    def __init__(self, rows):
        self.rows = rows

    def run_query(self, query, params=None, **_):
        return self.rows


def row(id_, label, name=None, rel_path=None, file_path=None, category="source"):
    return {"id": id_, "label": label, "name": name, "rel_path": rel_path, "file_path": file_path,
            "line": 10, "category": category, "language": "python"}


def test_exact_id_wins():
    rows = [row("func:a:tests/t.py:helper", "Function", "helper", file_path="tests/t.py", category="test"),
            row("func:a:src/x.py:helper", "Function", "helper", file_path="src/x.py")]
    node = ImpactService(StubClient(rows)).find_target("a", "func:a:tests/t.py:helper")
    assert node["id"] == "func:a:tests/t.py:helper"


def test_name_match_prefers_source_over_tests_and_lists_alternatives():
    rows = [row("func:a:tests/t.py:helper", "Function", "helper", file_path="tests/t.py", category="test"),
            row("func:a:src/x.py:helper", "Function", "helper", file_path="src/x.py")]
    node = ImpactService(StubClient(rows)).find_target("a", "helper")
    assert node["filePath"] == "src/x.py"
    assert [a["filePath"] for a in node["alternatives"]] == ["tests/t.py"]


def test_no_match_returns_none():
    assert ImpactService(StubClient([])).find_target("a", "nothing") is None


def test_labels_use_qualified_method_names():
    n = ImpactService._node(row("func:a:src/flask/app.py:Flask.url_for#1100", "Function", "url_for",
                                file_path="src/flask/app.py"))
    assert (n["type"], n["label"], n["name"]) == ("function", "Flask.url_for", "url_for")
    f = ImpactService._node(row("file:a:src/flask/app.py", "File", rel_path="src/flask/app.py"))
    assert (f["type"], f["label"]) == ("file", "src/flask/app.py")
