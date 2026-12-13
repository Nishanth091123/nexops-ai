"""Idempotency-Key support for create endpoints: a retried request returns the same resource.

Keys are scoped per user and operation and remembered for 24 hours in Redis. Without Redis
the header is ignored (the request is processed normally) and a warning is logged.
"""

from __future__ import annotations

import uuid
from functools import lru_cache

import redis
import structlog

from nexops.core.config import get_settings

log = structlog.get_logger(__name__)
TTL_SECONDS = 24 * 3600


@lru_cache
def _client() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url, socket_connect_timeout=1, socket_timeout=1
    )


def _key(scope: str, user_id: uuid.UUID, key: str) -> str:
    return f"idem:{scope}:{user_id}:{key[:64]}"


def lookup(scope: str, user_id: uuid.UUID, key: str | None) -> uuid.UUID | None:
    if not key:
        return None
    try:
        value = _client().get(_key(scope, user_id, key))
    except redis.RedisError:
        log.warning("idempotency_unavailable")
        return None
    return uuid.UUID(value.decode()) if isinstance(value, bytes) else None


def remember(scope: str, user_id: uuid.UUID, key: str | None, resource_id: uuid.UUID) -> None:
    if not key:
        return
    try:
        _client().set(_key(scope, user_id, key), str(resource_id), ex=TTL_SECONDS, nx=True)
    except redis.RedisError:
        log.warning("idempotency_unavailable")
