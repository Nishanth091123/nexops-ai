"""Engineer work on a ticket beyond the conversation: expected fix date (ETA), spare part /
material requests approved by a manager, and the resolution report written for management."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nexops.ai_platform.gateway import get_gateway
from nexops.ai_platform.prompts import REPLY_DRAFT, REPORT_DRAFT, prompt_version_id
from nexops.core.errors import AiNotConfigured, Conflict, Forbidden, NotFound, ValidationFailed
from nexops.modules.identity.application.principal import Principal
from nexops.modules.notifications.application.service import notify, ticket_changed
from nexops.modules.tickets.application import service as tickets
from nexops.modules.tickets.domain.constants import OPEN_STATUSES, TicketStatus
from nexops.modules.tickets.domain.sla import format_number
from nexops.modules.tickets.infrastructure.models import (
    OPEN_PART_STATUSES,
    PartRequest,
    ResolutionReport,
    Ticket,
    TicketComment,
)

OPEN = {s.value for s in OPEN_STATUSES}
APPROVE = "parts.approve"
UPDATE = "ticket.update"
# Who may move a part request to each status, from which status.
_PROGRESS = {"ordered": ("approved",), "received": ("ordered", "approved")}


def _now() -> datetime:
    return datetime.now(UTC)


def _staff_ticket(db: Session, p: Principal, ticket_id: uuid.UUID) -> Ticket:
    if not p.can(UPDATE):
        raise Forbidden("Only IT staff can do this.")
    return tickets.visible_ticket(db, p, ticket_id)


def _audit(p: Principal, db: Session, t: Ticket, action: str, after: dict[str, Any]) -> None:
    tickets._audit(db, p, t, action, after=after)


# ----------------------------------------------------------------------------- ETA
def set_eta(db: Session, p: Principal, ticket_id: uuid.UUID, eta: datetime | None) -> Ticket:
    t = _staff_ticket(db, p, ticket_id)
    if t.status not in OPEN:
        raise Conflict("An expected fix date can only be set on open tickets.", code="not_open")
    if eta is not None and eta.tzinfo is None:
        raise ValidationFailed(
            "Give the date with a time zone.", details=[{"field": "eta_at", "issue": "naive"}]
        )
    if eta is not None and eta < t.created_at:
        raise ValidationFailed(
            "The expected fix date cannot be before the ticket was raised.",
            details=[{"field": "eta_at", "issue": "before created_at"}],
        )
    old = t.eta_at
    t.eta_at = eta
    tickets.take_over(db, t, p)
    tickets.record_history(
        db,
        t,
        p.id,
        "eta_set",
        "eta_at",
        old.isoformat() if old else None,
        eta.isoformat() if eta else None,
    )
    _audit(p, db, t, "ticket.eta_set", {"eta_at": eta.isoformat() if eta else None})
    if eta is not None:
        notify(
            db,
            tenant_id=t.tenant_id,
            user_ids=[t.requester_id],
            kind="ticket_eta",
            title=f"Expected fix date for {format_number(t.number)}",
            body=f"IT expects to fix this by {eta:%d %b %Y}.",
            link=f"/tickets/{t.id}",
            exclude=p.id,
        )
    ticket_changed(db, t.tenant_id, t.id, "eta")
    db.commit()
    return t


# ----------------------------------------------------------------------------- part requests
def list_for_ticket(db: Session, p: Principal, ticket_id: uuid.UUID) -> list[PartRequest]:
    t = _staff_ticket(db, p, ticket_id)
    return list(
        db.scalars(
            select(PartRequest)
            .where(PartRequest.ticket_id == t.id)
            .order_by(PartRequest.created_at.desc())
        )
    )


def waiting_for_parts(db: Session, ticket_id: uuid.UUID) -> bool:
    return bool(
        db.scalar(
            select(func.count()).where(
                PartRequest.ticket_id == ticket_id, PartRequest.status.in_(OPEN_PART_STATUSES)
            )
        )
    )


def request_part(
    db: Session,
    p: Principal,
    ticket_id: uuid.UUID,
    *,
    item: str,
    quantity: int,
    reason: str,
    estimated_cost: int | None,
) -> PartRequest:
    t = _staff_ticket(db, p, ticket_id)
    if t.status not in OPEN:
        raise Conflict("Parts can only be requested for open tickets.", code="not_open")
    tickets.take_over(db, t, p)
    pr = PartRequest(
        id=uuid.uuid4(),
        tenant_id=t.tenant_id,
        ticket_id=t.id,
        requested_by_id=p.id,
        item=item.strip(),
        quantity=quantity,
        reason=reason.strip(),
        estimated_cost=estimated_cost,
        status="requested",
    )
    db.add(pr)
    tickets.record_history(db, t, p.id, "part_requested", "part", None, f"{quantity} x {pr.item}")
    _audit(p, db, t, "part.requested", {"part_request_id": str(pr.id), "item": pr.item})
    notify(
        db,
        tenant_id=t.tenant_id,
        user_ids=tickets.users_with_permission(db, t.tenant_id, APPROVE),
        kind="part_requested",
        title=f"Approval needed: {quantity} x {pr.item} for {format_number(t.number)}",
        body=pr.reason[:500],
        link="/manage/approvals",
        exclude=p.id,
    )
    ticket_changed(db, t.tenant_id, t.id, "part_requested")
    db.commit()
    return pr


def _own_request(db: Session, p: Principal, request_id: uuid.UUID) -> tuple[PartRequest, Ticket]:
    pr = db.get(PartRequest, request_id)
    if pr is None or pr.tenant_id != p.tenant_id:
        raise NotFound("Part request not found.")
    t = db.get(Ticket, pr.ticket_id)
    if t is None or not (p.can(APPROVE) or tickets.can_see(db, p, t)):
        raise NotFound("Part request not found.")
    return pr, t


def list_pending(db: Session, p: Principal, status: str | None) -> list[tuple[PartRequest, Ticket]]:
    if not p.can(APPROVE):
        raise Forbidden("Only IT managers and owners can review part requests.")
    stmt = (
        select(PartRequest, Ticket)
        .join(Ticket, Ticket.id == PartRequest.ticket_id)
        .where(PartRequest.tenant_id == p.tenant_id)
        .order_by(PartRequest.created_at.desc())
        .limit(200)
    )
    if status:
        stmt = stmt.where(PartRequest.status == status)
    return [(pr, t) for pr, t in db.execute(stmt).all()]


def decide(
    db: Session, p: Principal, request_id: uuid.UUID, approve: bool, note: str | None
) -> PartRequest:
    if not p.can(APPROVE):
        raise Forbidden("Only IT managers and owners can approve part requests.")
    pr, t = _own_request(db, p, request_id)
    if pr.status != "requested":
        raise Conflict("This request has already been decided.", code="already_decided")
    if pr.requested_by_id == p.id:
        raise Forbidden("You cannot approve your own request; another manager must decide.")
    pr.status = "approved" if approve else "rejected"
    pr.decided_by_id, pr.decided_at = p.id, _now()
    pr.decision_note = (note or "").strip() or None
    tickets.record_history(db, t, p.id, f"part_{pr.status}", "part", None, pr.item)
    _audit(p, db, t, f"part.{pr.status}", {"part_request_id": str(pr.id), "note": pr.decision_note})
    notify(
        db,
        tenant_id=t.tenant_id,
        user_ids=[pr.requested_by_id],
        kind="part_decided",
        title=f"{pr.item} for {format_number(t.number)} was {pr.status}",
        body=pr.decision_note,
        link=f"/tickets/{t.id}",
        exclude=p.id,
    )
    ticket_changed(db, t.tenant_id, t.id, "part_decided")
    db.commit()
    return pr


def progress(db: Session, p: Principal, request_id: uuid.UUID, status: str) -> PartRequest:
    pr, t = _own_request(db, p, request_id)
    if not (p.can(APPROVE) or (p.can(UPDATE) and tickets.can_see(db, p, t))):
        raise Forbidden("Only IT staff can update part requests.")
    if status == "cancelled":
        if pr.status not in OPEN_PART_STATUSES:
            raise Conflict("Only open requests can be cancelled.", code="invalid_transition")
    elif pr.status not in _PROGRESS.get(status, ()):
        raise Conflict(
            f"A request that is {pr.status} cannot become {status}.", code="invalid_transition"
        )
    old, pr.status = pr.status, status
    tickets.record_history(db, t, p.id, "part_status", "part", old, f"{pr.item}: {status}")
    _audit(p, db, t, "part.status_changed", {"part_request_id": str(pr.id), "status": status})
    ticket_changed(db, t.tenant_id, t.id, "part_status")
    db.commit()
    return pr


# ----------------------------------------------------------------------------- reports
def get_report(db: Session, p: Principal, ticket_id: uuid.UUID) -> ResolutionReport | None:
    t = _staff_ticket(db, p, ticket_id)
    return db.scalar(select(ResolutionReport).where(ResolutionReport.ticket_id == t.id))


def save_report(
    db: Session, p: Principal, ticket_id: uuid.UUID, fields: dict[str, Any]
) -> ResolutionReport:
    t = _staff_ticket(db, p, ticket_id)
    report = db.scalar(select(ResolutionReport).where(ResolutionReport.ticket_id == t.id))
    created = report is None
    if report is None:
        report = ResolutionReport(id=uuid.uuid4(), tenant_id=t.tenant_id, ticket_id=t.id)
        db.add(report)
    for name in ("summary", "root_cause", "fix", "parts_used", "time_spent_minutes"):
        setattr(report, name, fields.get(name))
    report.author_id = p.id
    report.ai_drafted = False  # a person saved it, so it is their report now
    tickets.record_history(db, t, p.id, "report_saved" if created else "report_updated")
    _audit(p, db, t, "ticket.report_saved", {"report_id": str(report.id)})
    db.commit()
    return report


def draft_report(db: Session, p: Principal, ticket_id: uuid.UUID) -> dict[str, str]:
    """AI draft of the report from the ticket's own data. Not saved: a person reviews it."""
    t = _staff_ticket(db, p, ticket_id)
    gateway = get_gateway()
    if not gateway.configured:
        raise AiNotConfigured(
            "AI drafting needs an LLM: set GEMINI_API_KEY (or a fallback LLM). You can still "
            "write the report yourself."
        )
    comments = db.scalars(
        select(TicketComment)
        .where(TicketComment.ticket_id == t.id)
        .order_by(TicketComment.created_at)
        .limit(40)
    )
    parts = db.scalars(select(PartRequest).where(PartRequest.ticket_id == t.id))
    lines = [
        f"Number: {format_number(t.number)}",
        f"Title: {t.title}",
        f"Description: {t.description[:2000]}",
        f"Status: {t.status}",
        f"Resolution notes: {(t.resolution_notes or 'none')[:2000]}",
        "Conversation and notes:",
        *(f"- {'internal note' if c.is_internal else 'reply'}: {c.body[:600]}" for c in comments),
        "Part requests:",
        *(f"- {r.quantity} x {r.item} ({r.status}): {r.reason[:200]}" for r in parts),
    ]
    pv = prompt_version_id(db, REPORT_DRAFT)
    db.commit()
    data, _ = gateway.generate(
        REPORT_DRAFT,
        {"ticket": "\n".join(lines)[:12000]},
        tenant_id=p.tenant_id,
        user_id=p.id,
        service="report_draft",
        prompt_version_id=pv,
        json_output=True,
    )
    if not isinstance(data, dict):
        raise AiNotConfigured("The AI did not return a usable draft. Write the report yourself.")
    return {
        k: str(data.get(k, "")).strip()[:4000]
        for k in ("summary", "root_cause", "fix", "parts_used")
    }


def list_reports(
    db: Session, p: Principal, *, limit: int, since: datetime | None
) -> list[tuple[ResolutionReport, Ticket]]:
    if not p.can("analytics.view"):
        raise Forbidden("Only managers can read management reports.")
    stmt = (
        select(ResolutionReport, Ticket)
        .join(Ticket, Ticket.id == ResolutionReport.ticket_id)
        .where(ResolutionReport.tenant_id == p.tenant_id)
        .order_by(ResolutionReport.updated_at.desc())
        .limit(limit)
    )
    if since:
        stmt = stmt.where(ResolutionReport.updated_at >= since)
    return [(r, t) for r, t in db.execute(stmt).all()]


__all__ = [
    "TicketStatus",
    "decide",
    "draft_report",
    "get_report",
    "list_for_ticket",
    "list_pending",
    "list_reports",
    "progress",
    "request_part",
    "save_report",
    "set_eta",
    "waiting_for_parts",
]


# ----------------------------------------------------------------------------- reply drafts
def suggest_reply(db: Session, p: Principal, ticket_id: uuid.UUID, kind: str) -> str:
    """AI draft of a reply or resolution note. Returned for the engineer to edit; never sent.

    Only the public conversation goes to the model: the text is meant for the employee, so
    internal notes are left out.
    """
    t = _staff_ticket(db, p, ticket_id)
    gateway = get_gateway()
    if not gateway.configured:
        raise AiNotConfigured(
            "AI suggestions need an LLM: set GEMINI_API_KEY (or a fallback LLM). The quick "
            "replies still work without one."
        )
    comments = db.scalars(
        select(TicketComment)
        .where(TicketComment.ticket_id == t.id, TicketComment.is_internal.is_(False))
        .order_by(TicketComment.created_at.desc())
        .limit(20)
    ).all()
    parts = db.scalars(select(PartRequest).where(PartRequest.ticket_id == t.id))
    who: dict[uuid.UUID | None, str] = {t.requester_id: "employee"}
    lines = [
        f"Number: {format_number(t.number)}",
        f"Title: {t.title}",
        f"Description: {t.description[:2000]}",
        f"Status: {t.status}",
        f"Expected fix date: {t.eta_at:%d %b %Y}" if t.eta_at else "Expected fix date: not set",
        "Conversation (oldest first):",
        *(f"- {who.get(c.author_id, 'IT')}: {c.body[:600]}" for c in reversed(comments)),
        "Part requests:",
        *(f"- {r.quantity} x {r.item}: {r.status}" for r in parts),
    ]
    pv = prompt_version_id(db, REPLY_DRAFT)
    db.commit()
    data, _ = gateway.generate(
        REPLY_DRAFT,
        {"kind": kind, "ticket": "\n".join(lines)[:12000]},
        tenant_id=p.tenant_id,
        user_id=p.id,
        service="reply_draft",
        prompt_version_id=pv,
        json_output=True,
    )
    text = str(data.get("text", "")).strip() if isinstance(data, dict) else ""
    if not text:
        raise AiNotConfigured("The AI did not return a usable draft. Write the reply yourself.")
    return text[:4000]
