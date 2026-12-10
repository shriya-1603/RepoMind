"""Password hashing and JWT helpers for RepoMind user accounts."""
import datetime
import os
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Deque, Dict, Optional

import bcrypt
import jwt

STORAGE_DIR = Path(__file__).resolve().parents[2] / 'storage'
_SECRET_FILE = STORAGE_DIR / '.jwt_secret'

JWT_ALGORITHM = 'HS256'
TOKEN_TTL = datetime.timedelta(days=int(os.getenv('AUTH_TOKEN_TTL_DAYS', '7')))
BCRYPT_ROUNDS = 12
# bcrypt only looks at the first 72 bytes, so longer passwords are rejected.
MAX_PASSWORD_BYTES = 72
MIN_PASSWORD_LENGTH = 8


def _load_secret() -> str:
    env_secret = os.getenv('JWT_SECRET')
    if env_secret:
        return env_secret
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    if _SECRET_FILE.exists():
        return _SECRET_FILE.read_text().strip()
    secret = secrets.token_urlsafe(64)
    _SECRET_FILE.write_text(secret)
    os.chmod(_SECRET_FILE, 0o600)
    return secret


JWT_SECRET = _load_secret()

# Used so a login for an unknown email takes as long as one for a real email.
_DUMMY_HASH = bcrypt.hashpw(b'repomind-dummy-password', bcrypt.gensalt(BCRYPT_ROUNDS))


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt(BCRYPT_ROUNDS)).decode('utf-8')


def verify_password(password: str, password_hash: Optional[str]) -> bool:
    candidate = password.encode('utf-8')
    if not password_hash:
        bcrypt.checkpw(candidate, _DUMMY_HASH)
        return False
    try:
        return bcrypt.checkpw(candidate, password_hash.encode('utf-8'))
    except ValueError:
        return False


def password_problem(password: str) -> Optional[str]:
    if len(password) < MIN_PASSWORD_LENGTH:
        return f'Password must be at least {MIN_PASSWORD_LENGTH} characters.'
    if len(password.encode('utf-8')) > MAX_PASSWORD_BYTES:
        return f'Password must be at most {MAX_PASSWORD_BYTES} bytes.'
    return None


def create_access_token(user_id: int) -> str:
    now = datetime.datetime.now(datetime.timezone.utc)
    payload = {
        'sub': str(user_id),
        'iat': now,
        'exp': now + TOKEN_TTL,
        'jti': secrets.token_hex(8),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> Optional[int]:
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM], options={'require': ['exp', 'sub']})
        return int(payload['sub'])
    except (jwt.PyJWTError, ValueError, KeyError):
        return None


class LoginRateLimiter:
    """In-memory limiter on failed logins, keyed by client IP and email."""

    def __init__(self, max_failures: int = 10, window_seconds: int = 15 * 60):
        self.max_failures = max_failures
        self.window = window_seconds
        self._failures: Dict[str, Deque[float]] = defaultdict(deque)

    def _prune(self, key: str) -> Deque[float]:
        q = self._failures[key]
        cutoff = time.time() - self.window
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def is_blocked(self, key: str) -> bool:
        return len(self._prune(key)) >= self.max_failures

    def record_failure(self, key: str) -> None:
        self._prune(key).append(time.time())

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)


login_limiter = LoginRateLimiter()
