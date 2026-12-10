from pathlib import Path
from typing import List
import os

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, 'true' if default else 'false').strip().lower() in ('1', 'true', 'yes', 'on')


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_list(name: str, default: str) -> List[str]:
    return [item.strip().lower() for item in os.getenv(name, default).split(',') if item.strip()]


class Settings:
    def __init__(self):
        self.app_name = os.getenv('APP_NAME', 'RepoMind Backend')
        self.redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
        self.cors_origins = os.getenv('CORS_ORIGINS', 'http://localhost:5173').split(',')
        self.debug = _env_bool('DEBUG', True)

        # Neo4j graph database
        self.neo4j_uri = os.getenv('NEO4J_URI', 'bolt://localhost:7687')
        self.neo4j_username = os.getenv('NEO4J_USERNAME', 'neo4j')
        self.neo4j_password = os.getenv('NEO4J_PASSWORD', 'password')
        self.neo4j_max_pool_size = _env_int('NEO4J_MAX_POOL_SIZE', 50)
        # How long a successful connectivity check is trusted before re-checking.
        self.neo4j_health_ttl_s = _env_int('NEO4J_HEALTH_TTL_S', 30)

        # Repository ingestion safety
        # Only https URLs on these hosts may be cloned (blocks SSRF to internal hosts).
        self.allowed_git_hosts = _env_list('REPOMIND_ALLOWED_GIT_HOSTS', 'github.com,gitlab.com,bitbucket.org')
        # Analyzing a directory on the server's own disk is a dev-only feature.
        self.allow_local_analysis = _env_bool('REPOMIND_ALLOW_LOCAL', False)
        # When true, starting an analysis requires a signed-in user.
        self.require_auth_for_analysis = _env_bool('REPOMIND_REQUIRE_AUTH_FOR_ANALYSIS', False)

        # Rate limits on starting analyses: max requests per window.
        self.rate_limit_window_s = _env_int('REPOMIND_RATE_LIMIT_WINDOW_S', 3600)
        self.rate_limit_user = _env_int('REPOMIND_RATE_LIMIT_USER', 30)
        self.rate_limit_anonymous = _env_int('REPOMIND_RATE_LIMIT_ANON', 5)

        # Local storage locations
        self.storage_dir = Path(os.getenv('REPOMIND_STORAGE_DIR', str(BACKEND_DIR / 'storage')))
        self.facts_cache_dir = Path(os.getenv('REPOMIND_FACTS_CACHE_DIR', str(self.storage_dir / 'facts_cache')))


settings = Settings()
