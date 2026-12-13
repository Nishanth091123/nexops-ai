"""/audit-logs endpoint (newest first, keyset pagination)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import and_, or_, select

from nexops.api.deps import DbSession, Principal, require
from nexops.core.errors import AppError
from nexops.core.pagination import decode_cursor, encode_cursor
from nexops.modules.audit.infrastructure.models import AuditLog
from nexops.modules.identity.infrastructure.models import User
from nexops.modules.tickets.api.schemas import UserRef

router = APIRouter(tags=["Audit"])
Auditor = Annotated[Principal, Depends(require("audit.read"))]


class AuditEntry(BaseModel):
    id: uuid.UUID
    actor: UserRef | None
    actor_type: Literal["user", "ai", "system"]
    action: str
    entity_type: str
    entity_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    ip_address: str | None
    request_id: str | None
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditEntry]
    next_cursor: str | None


@router.get("/audit-logs", operation_id="listAuditLogs")
def list_audit_logs(
    p: Auditor,
    db: DbSession,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    actor_id: uuid.UUID | None = None,
    action: Annotated[str | None, Query(max_length=80)] = None,
    entity_type: Annotated[str | None, Query(max_length=40)] = None,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None,
) -> AuditPage:
    stmt = select(AuditLog).where(AuditLog.tenant_id == p.tenant_id)
    if actor_id:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action, autoescape=True))
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if from_:
        stmt = stmt.where(AuditLog.created_at >= from_)
    if to:
        stmt = stmt.where(AuditLog.created_at <= to)
    raw = decode_cursor(cursor, 2)
    if raw:
        try:
            at, rid = datetime.fromisoformat(raw[0]), uuid.UUID(raw[1])
        except (TypeError, ValueError) as exc:
            raise AppError("The page cursor is not valid.", code="invalid_cursor") from exc
        stmt = stmt.where(
            or_(AuditLog.created_at < at, and_(AuditLog.created_at == at, AuditLog.id < rid))
        )
    rows = list(
        db.scalars(stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit + 1))
    )
    page = rows[:limit]
    ids = {r.actor_id for r in page if r.actor_id}
    names = (
        dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all())
        if ids
        else {}
    )
    return AuditPage(
        items=[
            AuditEntry(
                id=r.id,
                actor=UserRef(id=r.actor_id, full_name=names.get(r.actor_id, "Deleted user"))
                if r.actor_id
                else None,
                actor_type=r.actor_type,
                action=r.action,
                entity_type=r.entity_type,
                entity_id=r.entity_id,
                before=r.before,
                after=r.after,
                ip_address=str(r.ip_address) if r.ip_address else None,
                request_id=r.request_id,
                created_at=r.created_at,
            )
            for r in page
        ],
        next_cursor=encode_cursor([page[-1].created_at.isoformat(), str(page[-1].id)])
        if len(rows) > limit
        else None,
    )
