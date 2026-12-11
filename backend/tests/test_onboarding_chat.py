from app.services.onboarding_chat_service import OnboardingChatService, _cited_paths


class _Block:
    def __init__(self, text):
        self.type = "text"
        self.text = text


class _Response:
    def __init__(self, text, stop_reason="end_turn"):
        self.content = [_Block(text)]
        self.stop_reason = stop_reason
        self.model = "claude-opus-5-5"


class StubAnthropic:
    def __init__(self, text, stop_reason="end_turn"):
        self.calls = []
        self.beta = self
        self.messages = self
        self._resp = _Response(text, stop_reason)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._resp


HITS = [
    {"id": "func:a:src/app.py:App.wsgi_app", "type": "function", "name": "App.wsgi_app",
     "filePath": "src/app.py", "lineStart": 10, "snippet": "The WSGI application."},
    {"id": "func:a:src/ctx.py:push", "type": "function", "name": "push",
     "filePath": "src/ctx.py", "lineStart": 5, "snippet": None},
]


class Svc(OnboardingChatService):
    def _retrieve(self, analysis_id, question):
        return HITS

    def _facts(self, analysis_id):
        return {"totalFiles": 2, "repositoryIntelligence": {"projectPurpose": {"description": "A web framework."}}}

    def _code_snippets(self, analysis_id, ids):
        return {"func:a:src/app.py:App.wsgi_app": "def wsgi_app(self, environ): ..."}


def test_prompt_is_grounded_and_sources_are_checked():
    stub = StubAnthropic("Requests enter at `App.wsgi_app` in `src/app.py:10`; see also `src/other.py`.")
    out = Svc(None, stub).answer("a", "demo", "How is a request handled?",
                                 history=[{"role": "assistant", "content": "welcome"},
                                          {"role": "user", "content": "q1"}, {"role": "assistant", "content": "a1"}])
    call = stub.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["fallbacks"] == "default" and call["betas"] == ["server-side-fallback-2026-07-01"]
    # history starts with the user; context and question are in the last user turn
    assert [m["role"] for m in call["messages"]] == ["user", "assistant", "user"]
    ctx = call["messages"][-1]["content"]
    assert "A web framework." in ctx and "src/app.py:10" in ctx and "def wsgi_app" in ctx
    assert ctx.rstrip().endswith("How is a request handled?")
    assert out["sources"] == [{"file": "src/app.py", "line": 10, "name": "App.wsgi_app"}]
    assert out["unverifiedPaths"] == ["src/other.py"]


def test_refusal_is_reported_not_shown_as_answer():
    out = Svc(None, StubAnthropic("", stop_reason="refusal")).answer("a", "demo", "q")
    assert out["refused"] and out["sources"] == []


def test_cited_paths_ignores_dotted_names():
    assert _cited_paths("`Flask.wsgi_app` in `src/flask/app.py:1515` and app.py") == {"src/flask/app.py", "app.py"}
