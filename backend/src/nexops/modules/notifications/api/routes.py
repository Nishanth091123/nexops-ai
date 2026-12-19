"""/notifications endpoints, including the live SSE stream."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

import redis.asyncio as aioredis
from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, update

from nexops.api.deps import AppSettings, CurrentPrincipal, DbSession
from nexops.core.events import staff_channel, user_channel
from nexops.modules.notifications.infrastructure.models import Notification

router = APIRouter(prefix="/notifications", tags=["Notifications"])
HEARTBEAT_SECONDS = 15.0


class NotificationOut(BaseModel):
    id: uuid.UUID
    kind: str
    title: str
    body: str | None
    link: str | None
    read_at: datetime | None
    created_at: datetime


class NotificationList(BaseModel):
    unread_count: int
    items: list[NotificationOut]


class MarkRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[uuid.UUID] | None = None


@router.get("", operation_id="listNotifications")
def list_notifications(
    p: CurrentPrincipal,
    db: DbSession,
    unread: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> NotificationList:
    base = select(Notification).where(Notification.user_id == p.id)
    if unread:
        base = base.where(Notification.read_at.is_(None))
    rows = db.scalars(
        base.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit)
    )
    count = (
        db.scalar(
            select(func.count()).where(Notification.user_id == p.id, Notification.read_at.is_(None))
        )
        or 0
    )
    return NotificationList(
        unread_count=count,
        items=[
            NotificationOut(
                id=n.id,
                kind=n.kind,
                title=n.title,
                body=n.body,
                link=n.link,
                read_at=n.read_at,
                created_at=n.created_at,
            )
            for n in rows
        ],
    )


@router.post("/read", operation_id="markNotificationsRead", status_code=status.HTTP_204_NO_CONTENT)
def mark_read(body: MarkRead, p: CurrentPrincipal, db: DbSession) -> Response:
    stmt = update(Notification).where(Notification.user_id == p.id, Notification.read_at.is_(None))
    if body.ids is not None:
        stmt = stmt.where(Notification.id.in_(body.ids))
    db.execute(stmt.values(read_at=datetime.now(UTC)))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def event_stream(request: Request, redis_url: str, channels: list[str]) -> AsyncIterator[str]:
    client = aioredis.from_url(redis_url)
    pubsub = client.pubsub()
    try:
        await pubsub.subscribe(*channels)
        yield "event: ready\ndata: {}\n\n"
        while not await request.is_disconnected():
            message = await pubsub.get_message(
                ignore_subscribe_messages=True, timeout=HEARTBEAT_SECONDS
            )
            if message is None:
                yield ": keep-alive\n\n"
                continue
            raw = (
                message["data"].decode()
                if isinstance(message["data"], bytes)
                else str(message["data"])
            )
            try:
                kind = json.loads(raw).get("kind", "message")
            except ValueError:
                continue
            yield f"event: {kind}\ndata: {raw}\n\n"
            await asyncio.sleep(0)
    finally:
        await pubsub.aclose()
        await client.aclose()


@router.get("/stream", operation_id="streamNotifications")
def stream(
    request: Request, p: CurrentPrincipal, settings: AppSettings, db: DbSession
) -> StreamingResponse:
    channels = [user_channel(p.id)]
    if p.can("dashboard.view", "ticket.read.all"):
        channels.append(staff_channel(p.tenant_id))
    # The stream can stay open for hours and needs only Redis: hand the database connection
    # back to the pool now, or every open browser tab would hold one (pool exhaustion).
    db.close()
    return StreamingResponse(
        event_stream(request, settings.redis_url, channels),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
