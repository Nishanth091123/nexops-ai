"""ETA, spare part requests (manager approval) and management reports on tickets."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from nexops.api.deps import DbSession, Principal, require
from nexops.core import rate_limit
from nexops.core.invariants import present
from nexops.modules.tickets.api.schemas import TicketDetail, UserRef
from nexops.modules.tickets.application import serializers, work
from nexops.modules.tickets.domain.sla import format_number
from nexops.modules.tickets.infrastructure.models import PartRequest, ResolutionReport, Ticket

router = APIRouter()
Staff = Annotated[Principal, Depends(require("ticket.update"))]
Approver = Annotated[Principal, Depends(require("parts.approve"))]
Analyst = Annotated[Principal, Depends(require("analytics.view"))]
PartStatus = Literal["requested", "approved", "rejected", "ordered", "received", "cancelled"]


class EtaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    eta_at: datetime | None


class PartRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: str = Field(min_length=2, max_length=200)
    quantity: int = Field(default=1, ge=1, le=1000)
    reason: str = Field(min_length=5, max_length=2000)
    estimated_cost: int | None = Field(default=None, ge=0, le=100_000_000)


class PartDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=2000)


class PartProgress(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ordered", "received", "cancelled"]


class TicketRef(BaseModel):
    id: uuid.UUID
    number: str
    title: str
    priority: str
    status: str


class PartRequestOut(BaseModel):
    id: uuid.UUID
    ticket: TicketRef
    item: str
    quantity: int
    reason: str
    estimated_cost: int | None
    status: PartStatus
    requested_by: UserRef | None
    decided_by: UserRef | None
    decided_at: datetime | None
    decision_note: str | None
    created_at: datetime


class ReportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=5, max_length=4000)
    root_cause: str | None = Field(default=None, max_length=4000)
    fix: str = Field(min_length=5, max_length=4000)
    parts_used: str | None = Field(default=None, max_length=2000)
    time_spent_minutes: int | None = Field(default=None, ge=0, le=60 * 24 * 365)


class ReportDraft(BaseModel):
    summary: str
    root_cause: str
    fix: str
    parts_used: str
    ai_generated: Literal[True] = True


class ReportOut(BaseModel):
    id: uuid.UUID
    ticket: TicketRef
    summary: str
    root_cause: str | None
    fix: str
    parts_used: str | None
    time_spent_minutes: int | None
    author: UserRef | None
    assignment_group: str | None
    updated_at: datetime


def _ref(t: Ticket) -> TicketRef:
    return TicketRef(
        id=t.id, number=format_number(t.number), title=t.title, priority=t.priority, status=t.status
    )


def _user(db: DbSession, user_id: uuid.UUID | None) -> UserRef | None:
    from nexops.modules.identity.infrastructure.models import User

    u = db.get(User, user_id) if user_id else None
    return UserRef(id=u.id, full_name=u.full_name) if u else None


def _part_out(db: DbSession, pr: PartRequest, t: Ticket) -> PartRequestOut:
    return PartRequestOut(
        id=pr.id,
        ticket=_ref(t),
        item=pr.item,
        quantity=pr.quantity,
        reason=pr.reason,
        estimated_cost=pr.estimated_cost,
        status=pr.status,
        requested_by=_user(db, pr.requested_by_id),
        decided_by=_user(db, pr.decided_by_id),
        decided_at=pr.decided_at,
        decision_note=pr.decision_note,
        created_at=pr.created_at,
    )


def _report_out(db: DbSession, r: ResolutionReport, t: Ticket) -> ReportOut:
    from nexops.modules.tickets.infrastructure.models import AssignmentGroup

    group = db.get(AssignmentGroup, t.assignment_group_id) if t.assignment_group_id else None
    return ReportOut(
        id=r.id,
        ticket=_ref(t),
        summary=r.summary,
        root_cause=r.root_cause,
        fix=r.fix,
        parts_used=r.parts_used,
        time_spent_minutes=r.time_spent_minutes,
        author=_user(db, r.author_id),
        assignment_group=group.name if group else None,
        updated_at=r.updated_at,
    )


@router.put("/tickets/{ticket_id}/eta", operation_id="setTicketEta", tags=["Tickets"])
def set_eta(ticket_id: uuid.UUID, body: EtaRequest, p: Staff, db: DbSession) -> TicketDetail:
    t = work.set_eta(db, p, ticket_id, body.eta_at)
    return serializers.detail(db, t, include_internal=True)


@router.get(
    "/tickets/{ticket_id}/part-requests", operation_id="listTicketPartRequests", tags=["Parts"]
)
def ticket_parts(ticket_id: uuid.UUID, p: Staff, db: DbSession) -> list[PartRequestOut]:
    rows = work.list_for_ticket(db, p, ticket_id)
    t = db.get(Ticket, ticket_id)
    return [_part_out(db, pr, t) for pr in rows] if t else []


@router.post(
    "/tickets/{ticket_id}/part-requests",
    operation_id="createPartRequest",
    tags=["Parts"],
    status_code=status.HTTP_201_CREATED,
)
def create_part(
    ticket_id: uuid.UUID, body: PartRequestCreate, p: Staff, db: DbSession
) -> PartRequestOut:
    pr = work.request_part(
        db,
        p,
        ticket_id,
        item=body.item,
        quantity=body.quantity,
        reason=body.reason,
        estimated_cost=body.estimated_cost,
    )
    t = present(db.get(Ticket, ticket_id), "ticket")
    return _part_out(db, pr, t)


@router.get("/part-requests", operation_id="listPartRequests", tags=["Parts"])
def list_parts(
    p: Approver, db: DbSession, status: PartStatus | None = None
) -> list[PartRequestOut]:
    return [_part_out(db, pr, t) for pr, t in work.list_pending(db, p, status)]


@router.post(
    "/part-requests/{request_id}/decision", operation_id="decidePartRequest", tags=["Parts"]
)
def decide_part(
    request_id: uuid.UUID, body: PartDecision, p: Approver, db: DbSession
) -> PartRequestOut:
    pr = work.decide(db, p, request_id, body.decision == "approve", body.note)
    t = present(db.get(Ticket, pr.ticket_id), "ticket")
    return _part_out(db, pr, t)


@router.post(
    "/part-requests/{request_id}/status", operation_id="updatePartRequestStatus", tags=["Parts"]
)
def progress_part(
    request_id: uuid.UUID, body: PartProgress, p: Staff, db: DbSession
) -> PartRequestOut:
    pr = work.progress(db, p, request_id, body.status)
    t = present(db.get(Ticket, pr.ticket_id), "ticket")
    return _part_out(db, pr, t)


@router.get("/tickets/{ticket_id}/report", operation_id="getTicketReport", tags=["Reports"])
def get_report(ticket_id: uuid.UUID, p: Staff, db: DbSession) -> ReportOut | None:
    r = work.get_report(db, p, ticket_id)
    t = db.get(Ticket, ticket_id)
    return _report_out(db, r, t) if r and t else None


@router.put("/tickets/{ticket_id}/report", operation_id="saveTicketReport", tags=["Reports"])
def save_report(ticket_id: uuid.UUID, body: ReportInput, p: Staff, db: DbSession) -> ReportOut:
    r = work.save_report(db, p, ticket_id, body.model_dump())
    t = present(db.get(Ticket, ticket_id), "ticket")
    return _report_out(db, r, t)


@router.post(
    "/tickets/{ticket_id}/report/draft", operation_id="draftTicketReport", tags=["Reports"]
)
def draft_report(ticket_id: uuid.UUID, p: Staff, db: DbSession) -> ReportDraft:
    return ReportDraft(**work.draft_report(db, p, ticket_id))


class ReplySuggestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["reply", "resolution"] = "reply"


class ReplySuggestion(BaseModel):
    kind: Literal["reply", "resolution"]
    text: str
    ai_generated: Literal[True] = True


@router.post(
    "/tickets/{ticket_id}/reply-suggestion",
    operation_id="suggestTicketReply",
    tags=["Ticket Intelligence"],
)
def suggest_reply(
    ticket_id: uuid.UUID, body: ReplySuggestionRequest, p: Staff, db: DbSession
) -> ReplySuggestion:
    rate_limit.hit(f"reply-suggest:{p.id}", limit=30, window_seconds=300)
    return ReplySuggestion(kind=body.kind, text=work.suggest_reply(db, p, ticket_id, body.kind))


@router.get("/reports", operation_id="listReports", tags=["Reports"])
def list_reports(
    p: Analyst,
    db: DbSession,
    days: Annotated[int, Query(ge=1, le=365)] = 90,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[ReportOut]:
    since = datetime.now(UTC) - timedelta(days=days)
    return [_report_out(db, r, t) for r, t in work.list_reports(db, p, limit=limit, since=since)]


@router.get("/reports/export", operation_id="exportReports", tags=["Reports"])
def export_reports(
    p: Analyst, db: DbSession, days: Annotated[int, Query(ge=1, le=365)] = 90
) -> StreamingResponse:
    since = datetime.now(UTC) - timedelta(days=days)
    rows = work.list_reports(db, p, limit=5000, since=since)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Ticket",
            "Title",
            "Priority",
            "Group",
            "Summary",
            "Root cause",
            "Fix",
            "Parts used",
            "Minutes spent",
            "Author",
            "Updated",
        ]
    )
    for r, t in rows:
        out = _report_out(db, r, t)
        writer.writerow(
            [
                _safe(v)
                for v in (
                    out.ticket.number,
                    t.title,
                    t.priority,
                    out.assignment_group or "",
                    r.summary,
                    r.root_cause or "",
                    r.fix,
                    r.parts_used or "",
                    r.time_spent_minutes or "",
                    out.author.full_name if out.author else "",
                    r.updated_at.isoformat(),
                )
            ]
        )
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="management-reports.csv"'},
    )


def _safe(value: object) -> str:
    """Spreadsheet formula injection guard (same rule as the dashboard CSV export)."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text
