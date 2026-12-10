"""Tests for Phase 0: repo URL policy, rate limiting, local-analysis gate, shared Neo4j driver."""
import pytest
from fastapi.testclient import TestClient

from app.core.rate_limit import RateLimiter
from app.core.url_policy import RepoUrlError, validate_repo_url


@pytest.mark.parametrize('url,expected', [
    ('https://github.com/pallets/flask', 'https://github.com/pallets/flask'),
    ('https://github.com/pallets/flask.git', 'https://github.com/pallets/flask.git'),
    ('https://www.github.com/pallets/flask/', 'https://github.com/pallets/flask'),
    ('https://gitlab.com/group/sub/project', 'https://gitlab.com/group/sub/project'),
])
def test_valid_urls(url, expected):
    assert validate_repo_url(url) == expected


@pytest.mark.parametrize('url', [
    '', 'http://github.com/a/b', 'file:///etc/passwd', '/Users/me/repo',
    'https://169.254.169.254/latest/meta-data', 'https://localhost/a/b',
    'https://github.com.evil.com/a/b', 'https://user:pw@github.com/a/b',
    'https://github.com:8443/a/b', 'https://github.com/onlyowner',
    'https://github.com/a/b?x=1', 'https://github.com/../../etc',
])
def test_rejected_urls(url):
    with pytest.raises(RepoUrlError):
        validate_repo_url(url)


def test_rate_limiter_memory_fallback():
    rl = RateLimiter(redis_url='')
    assert [rl.hit('k', 3, 3600)[0] for _ in range(4)] == [True, True, True, False]
    allowed, retry = rl.hit('k', 3, 3600)
    assert not allowed and retry > 0
    assert rl.hit('other', 3, 3600)[0]


def test_rate_limiter_unreachable_redis_falls_back():
    rl = RateLimiter(redis_url='redis://127.0.0.1:1/0')
    assert rl.hit('k', 1, 60) == (True, 0)
    assert rl.hit('k', 1, 60)[0] is False


@pytest.fixture
def client(monkeypatch):
    from app.core.config import settings
    import app.api.routes as routes
    monkeypatch.setattr(settings, 'allow_local_analysis', False)
    monkeypatch.setattr(routes, 'analysis_rate_limiter', RateLimiter(redis_url=''))
    from app.main import app
    return TestClient(app)


def test_analyze_local_disabled_by_default(client):
    r = client.post('/analyze-local', json={'path': '/etc'})
    assert r.status_code == 404


def test_analyze_repo_rejects_disallowed_host(client):
    r = client.post('/analyze-repo', json={'repo_url': 'https://169.254.169.254/a/b'})
    assert r.status_code == 400
    assert 'hosted on' in r.json()['detail']


def test_analyze_repo_rate_limited(client, monkeypatch):
    from app.core.config import settings
    import app.api.routes as routes
    monkeypatch.setattr(settings, 'rate_limit_anonymous', 1)
    routes.analysis_rate_limiter.hit('ip:testclient', 1, settings.rate_limit_window_s)  # use up the quota
    r = client.post('/analyze-repo', json={'repo_url': 'https://github.com/a/b'})
    assert r.status_code == 429
    assert 'Retry-After' in r.headers


def test_analyze_repo_requires_auth_when_configured(client, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, 'require_auth_for_analysis', True)
    r = client.post('/analyze-repo', json={'repo_url': 'https://github.com/a/b'})
    assert r.status_code == 401


def test_neo4j_driver_is_shared(monkeypatch):
    from app.graph import neo4j_client as mod
    created = []

    class FakeDriver:
        def verify_connectivity(self):
            created.append('verify')

        def close(self):
            created.append('close')

    monkeypatch.setattr(mod.Neo4jClient, '_shared_driver', None)
    monkeypatch.setattr(mod.Neo4jClient, '_healthy_until', 0.0)
    monkeypatch.setattr(mod.GraphDatabase, 'driver', lambda *a, **k: created.append('driver') or FakeDriver())
    a, b = mod.Neo4jClient(), mod.Neo4jClient()
    assert a._driver is b._driver
    assert a.test_connection() and b.test_connection()
    a.close()
    assert created == ['driver', 'verify']  # one driver, one health check, close() keeps the pool
    mod.Neo4jClient.shutdown()
    assert created[-1] == 'close'
