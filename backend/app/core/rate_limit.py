"""Fixed-window rate limiting for expensive endpoints.

Counters live in Redis so every API process shares them. When Redis is not
reachable (for example in local development) the limiter falls back to a
per-process in-memory counter, and retries Redis after a short pause.
"""

import logging
import threading
import time
from typing import Dict, Optional, Tuple

from app.core.config import settings

logger = logging.getLogger(__name__)

_REDIS_RETRY_S = 60


class RateLimiter:
    def __init__(self, redis_url: Optional[str] = None, prefix: str = 'repomind:ratelimit') -> None:
        self._redis_url = redis_url if redis_url is not None else settings.redis_url
        self._prefix = prefix
        self._redis = None
        self._redis_down_until = 0.0
        self._lock = threading.Lock()
        self._memory: Dict[str, Tuple[int, float]] = {}

    def _get_redis(self):
        if not self._redis_url or time.monotonic() < self._redis_down_until:
            return None
        if self._redis is None:
            try:
                import redis  # imported lazily so the app runs without it
                self._redis = redis.Redis.from_url(
                    self._redis_url, socket_connect_timeout=0.2, socket_timeout=0.2,
                )
            except Exception as exc:
                logger.warning('Rate limiter: Redis client unavailable (%s); using in-memory counters', exc)
                self._redis_down_until = time.monotonic() + _REDIS_RETRY_S
                return None
        return self._redis

    def hit(self, key: str, limit: int, window_s: int) -> Tuple[bool, int]:
        """Count one request for ``key``.

        Returns ``(allowed, retry_after_seconds)``. ``retry_after`` is 0 when allowed.
        """
        if limit <= 0:
            return True, 0
        window = int(time.time() // window_s)
        client = self._get_redis()
        if client is not None:
            redis_key = f'{self._prefix}:{key}:{window}'
            try:
                pipe = client.pipeline()
                pipe.incr(redis_key)
                pipe.expire(redis_key, window_s)
                count = int(pipe.execute()[0])
                return self._verdict(count, limit, window, window_s)
            except Exception as exc:
                logger.warning('Rate limiter: Redis error (%s); using in-memory counters for %ss', exc, _REDIS_RETRY_S)
                self._redis_down_until = time.monotonic() + _REDIS_RETRY_S
                self._redis = None

        with self._lock:
            mem_key = f'{key}:{window}'
            count = self._memory.get(mem_key, (0, 0.0))[0] + 1
            self._memory[mem_key] = (count, time.time())
            if len(self._memory) > 10000:
                cutoff = time.time() - window_s
                self._memory = {k: v for k, v in self._memory.items() if v[1] >= cutoff}
        return self._verdict(count, limit, window, window_s)

    @staticmethod
    def _verdict(count: int, limit: int, window: int, window_s: int) -> Tuple[bool, int]:
        if count <= limit:
            return True, 0
        retry_after = max(1, int((window + 1) * window_s - time.time()))
        return False, retry_after


analysis_rate_limiter = RateLimiter()
