"""Fixed-window rate limiting backed by Redis (shared across API processes).

If Redis is unreachable the limiter falls back to an in-process window, so a Redis outage
degrades protection per process instead of disabling it or taking the API down.
"""

from __future__ import annotations

import contextlib
import threading
import time
from functools import lru_cache

import redis
import structlog

from nexops.core.config import get_settings
from nexops.core.errors import TooManyRequests

log = structlog.get_logger(__name__)

_local: dict[str, tuple[int, float]] = {}
_lock = threading.Lock()


@lru_cache
def _client() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url, socket_connect_timeout=1, socket_timeout=1
    )


def _hit_local(key: str, window: int) -> int:
    now = time.monotonic()
    with _lock:
        count, started = _local.get(key, (0, now))
        if now - started >= window:
            count, started = 0, now
        count += 1
        _local[key] = (count, started)
        return count


def hit(key: str, *, limit: int, window_seconds: int) -> None:
    """Count one hit for ``key``; raise 429 with Retry-After when the limit is exceeded."""
    full_key = f"rl:{key}"
    try:
        pipe = _client().pipeline()
        pipe.incr(full_key)
        pipe.expire(full_key, window_seconds, nx=True)
        pipe.ttl(full_key)
        count, _, ttl = pipe.execute()
        retry_after = max(int(ttl), 1)
    except redis.RedisError:
        log.warning("rate_limit_redis_unavailable")
        count = _hit_local(full_key, window_seconds)
        retry_after = window_seconds
    if int(count) > limit:
        raise TooManyRequests(
            "Too many requests. Please wait and try again.",
            headers={"Retry-After": str(retry_after)},
        )


def reset(key: str) -> None:
    with contextlib.suppress(redis.RedisError):
        _client().delete(f"rl:{key}")
    with _lock:
        _local.pop(f"rl:{key}", None)
