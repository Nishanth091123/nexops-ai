"""Real-time events for the notification stream (SSE), delivered through Redis pub/sub.

Services queue events on the SQLAlchemy session; they are published only after the
transaction commits, so clients never hear about changes that were rolled back.
"""

from __future__ import annotations

import json
import uuid
from functools import lru_cache
from typing import Any

import redis
import structlog
from sqlalchemy import event
from sqlalchemy.orm import Session

from nexops.core.config import get_settings

log = structlog.get_logger(__name__)
_PENDING = "nexops_pending_events"


def user_channel(user_id: uuid.UUID) -> str:
    return f"nexops:events:user:{user_id}"


def staff_channel(tenant_id: uuid.UUID) -> str:
    """Events for IT staff dashboards (users with ``dashboard.view``)."""
    return f"nexops:events:staff:{tenant_id}"


@lru_cache
def _client() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url, socket_connect_timeout=1, socket_timeout=1
    )


def queue_event(db: Session, channels: list[str], kind: str, data: dict[str, Any]) -> None:
    pending: list[tuple[str, str, dict[str, Any]]] = db.info.setdefault(_PENDING, [])
    pending.extend((channel, kind, data) for channel in channels)


def publish_now(channel: str, kind: str, data: dict[str, Any]) -> None:
    try:
        _client().publish(channel, json.dumps({"kind": kind, **data}, default=str))
    except redis.RedisError:
        # Notifications are still stored in the database; only the live push is lost.
        log.warning("event_publish_failed", kind=kind)


@event.listens_for(Session, "after_commit")
def _publish_after_commit(session: Session) -> None:
    pending = session.info.pop(_PENDING, None)
    for channel, kind, data in pending or ():
        publish_now(channel, kind, data)


@event.listens_for(Session, "after_rollback")
def _discard_after_rollback(session: Session) -> None:
    session.info.pop(_PENDING, None)
