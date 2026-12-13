"""Dashboard metrics, computed live from the database (no stored or hard-coded values).

Each KPI is returned for the selected range and for the previous period of equal length, so
the UI can show a trend. ``value`` is null when there is not enough data to compute it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Date, and_, cast, func, or_, select
from sqlalchemy.orm import Session, aliased

from nexops.modules.identity.infrastructure.models import User, role_permissions, user_roles
from nexops.modules.tickets.domain.constants import OPEN_STATUSES
from nexops.modules.tickets.domain.sla import AT_RISK_FRACTION, format_number
from nexops.modules.tickets.infrastructure.models import (
    AssignmentGroup,
    SatisfactionRating,
    Ticket,
    TicketCategory,
    TicketHistory,
)
from nexops.services.workflow_automation.models import (
    ApprovalRequest,
    AutomationWorkflow,
    WorkflowExecution,
)

RANGES = {"7d": 7, "30d": 30, "90d": 90}
_OPEN = tuple(s.value for s in OPEN_STATUSES)


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime
    prev_start: datetime

    @classmethod
    def for_range(cls, range_key: str, now: datetime | None = None) -> Window:
        end = now or datetime.now(UTC)
        days = RANGES[range_key]
        start = end - timedelta(days=days)
        return cls(start=start, end=end, prev_start=start - timedelta(days=days))


def _round(value: Any, digits: int = 1) -> float | None:
    return None if value is None else round(float(value), digits)


def _kpi(value: Any, previous: Any, unit: str, digits: int = 1) -> dict[str, Any]:
    return {"value": _round(value, digits), "previous": _round(previous, digits), "unit": unit}


def _open_at(db: Session, tenant_id: uuid.UUID, at: datetime) -> int:
    return (
        db.scalar(
            select(func.count()).where(
                Ticket.tenant_id == tenant_id,
                Ticket.created_at <= at,
                or_(Ticket.resolved_at.is_(None), Ticket.resolved_at > at),
                or_(Ticket.closed_at.is_(None), Ticket.closed_at > at),
            )
        )
        or 0
    )


def _period(db: Session, tenant_id: uuid.UUID, start: datetime, end: datetime) -> dict[str, Any]:
    created = (
        db.scalar(
            select(func.count()).where(
                Ticket.tenant_id == tenant_id, Ticket.created_at >= start, Ticket.created_at < end
            )
        )
        or 0
    )
    resolved_q = select(
        func.count(),
        func.avg(func.extract("epoch", Ticket.resolved_at - Ticket.created_at) / 3600.0),
        func.count().filter(Ticket.resolution_due_at.is_not(None)),
        func.count().filter(Ticket.resolved_at <= Ticket.resolution_due_at),
    ).where(Ticket.tenant_id == tenant_id, Ticket.resolved_at >= start, Ticket.resolved_at < end)
    resolved, avg_hours, with_sla, met = db.execute(resolved_q).one()
    satisfaction = db.scalar(
        select(func.avg(SatisfactionRating.score)).where(
            SatisfactionRating.tenant_id == tenant_id,
            SatisfactionRating.created_at >= start,
            SatisfactionRating.created_at < end,
        )
    )
    return {
        "created": created,
        "resolved": resolved or 0,
        "avg_hours": avg_hours,
        "compliance": (100.0 * met / with_sla) if with_sla else None,
        "satisfaction": satisfaction,
    }


def summary(db: Session, tenant_id: uuid.UUID, range_key: str) -> dict[str, Any]:
    w = Window.for_range(range_key)
    cur, prev = (
        _period(db, tenant_id, w.start, w.end),
        _period(db, tenant_id, w.prev_start, w.start),
    )
    pending = (
        db.scalar(
            select(func.count()).where(
                ApprovalRequest.tenant_id == tenant_id, ApprovalRequest.status == "pending"
            )
        )
        or 0
    )
    synthetic = (
        db.scalar(
            select(func.count()).where(
                Ticket.tenant_id == tenant_id,
                Ticket.is_synthetic.is_(True),
                or_(Ticket.created_at >= w.prev_start, Ticket.status.in_(_OPEN)),
            )
        )
        or 0
    )
    return {
        "range": range_key,
        "total": _kpi(cur["created"], prev["created"], "count", 0),
        "open": _kpi(_open_at(db, tenant_id, w.end), _open_at(db, tenant_id, w.start), "count", 0),
        "resolved": _kpi(cur["resolved"], prev["resolved"], "count", 0),
        "avg_resolution_hours": _kpi(cur["avg_hours"], prev["avg_hours"], "hours"),
        "sla_compliance": _kpi(cur["compliance"], prev["compliance"], "percent"),
        "satisfaction": _kpi(cur["satisfaction"], prev["satisfaction"], "score", 2),
        "pending_approvals": pending,
        "contains_synthetic": synthetic > 0,
    }


def trends(db: Session, tenant_id: uuid.UUID, range_key: str) -> list[dict[str, Any]]:
    w = Window.for_range(range_key)
    created_day = cast(func.timezone("UTC", Ticket.created_at), Date)
    resolved_day = cast(func.timezone("UTC", Ticket.resolved_at), Date)
    created = dict(
        db.execute(
            select(created_day, func.count())
            .where(Ticket.tenant_id == tenant_id, Ticket.created_at >= w.start)
            .group_by(created_day)
        ).all()
    )
    resolved = dict(
        db.execute(
            select(resolved_day, func.count())
            .where(Ticket.tenant_id == tenant_id, Ticket.resolved_at >= w.start)
            .group_by(resolved_day)
        ).all()
    )
    out: list[dict[str, Any]] = []
    day: date = w.start.date() + timedelta(days=1)
    while day <= w.end.date():
        out.append({"date": day, "created": created.get(day, 0), "resolved": resolved.get(day, 0)})
        day += timedelta(days=1)
    return out


def categories(db: Session, tenant_id: uuid.UUID, range_key: str) -> list[dict[str, Any]]:
    w = Window.for_range(range_key)
    name = func.coalesce(TicketCategory.name, "Uncategorised")
    rows = db.execute(
        select(name, func.count())
        .select_from(Ticket)
        .outerjoin(TicketCategory, TicketCategory.id == Ticket.category_id)
        .where(Ticket.tenant_id == tenant_id, Ticket.created_at >= w.start)
        .group_by(name)
        .order_by(func.count().desc())
    ).all()
    total = sum(c for _, c in rows) or 1
    return [{"category": n, "count": c, "share": round(c / total, 4)} for n, c in rows]


def _risk_expr(now: datetime) -> ColumnElement[bool]:
    window = func.extract("epoch", Ticket.resolution_due_at - Ticket.created_at)
    remaining = func.extract("epoch", Ticket.resolution_due_at - now)
    return and_(
        Ticket.sla_paused_since.is_(None),
        Ticket.resolution_due_at.is_not(None),
        or_(Ticket.resolution_due_at < now, remaining <= window * AT_RISK_FRACTION),
    )


def workload(db: Session, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    age = func.avg(func.extract("epoch", now - Ticket.created_at) / 3600.0)
    open_filter = and_(Ticket.tenant_id == tenant_id, Ticket.status.in_(_OPEN))
    risk = func.count().filter(_risk_expr(now))

    engineers = db.execute(
        select(User.id, User.full_name)
        .join(user_roles, user_roles.c.user_id == User.id)
        .join(role_permissions, role_permissions.c.role_id == user_roles.c.role_id)
        .where(
            User.tenant_id == tenant_id,
            User.status == "active",
            role_permissions.c.permission_code == "ticket.update",
        )
        .distinct()
    ).all()
    per_user = {
        r[0]: r[1:]
        for r in db.execute(
            select(Ticket.assignee_id, func.count(), risk, age)
            .where(open_filter, Ticket.assignee_id.is_not(None))
            .group_by(Ticket.assignee_id)
        ).all()
    }
    per_group = {
        r[0]: r[1:]
        for r in db.execute(
            select(Ticket.assignment_group_id, func.count(), risk, age)
            .where(open_filter, Ticket.assignment_group_id.is_not(None))
            .group_by(Ticket.assignment_group_id)
        ).all()
    }
    groups = db.execute(
        select(AssignmentGroup.id, AssignmentGroup.name).where(
            AssignmentGroup.tenant_id == tenant_id
        )
    ).all()

    def row(name: str, kind: str, stats: tuple[Any, ...] | None) -> dict[str, Any]:
        count, at_risk, avg_age = stats or (0, 0, None)
        return {
            "name": name,
            "kind": kind,
            "open": count,
            "at_risk": at_risk,
            "avg_age_hours": _round(avg_age),
        }

    out = [row(name, "engineer", per_user.get(uid)) for uid, name in engineers]
    out += [row(name, "group", per_group.get(gid)) for gid, name in groups]
    return sorted(out, key=lambda r: (r["kind"] != "engineer", -r["open"], r["name"]))


def activity(db: Session, tenant_id: uuid.UUID, limit: int) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    requester = aliased(User)
    for t, name in db.execute(
        select(Ticket, requester.full_name)
        .join(requester, requester.id == Ticket.requester_id)
        .where(Ticket.tenant_id == tenant_id)
        .order_by(Ticket.created_at.desc())
        .limit(limit)
    ).all():
        items.append(
            {
                "kind": "ticket_created",
                "title": f"{format_number(t.number)} created: {t.title}",
                "ticket_id": t.id,
                "actor": {"id": t.requester_id, "full_name": name},
                "created_at": t.created_at,
            }
        )
    assignee = aliased(User)
    for t, aid, name in db.execute(
        select(Ticket, assignee.id, assignee.full_name)
        .outerjoin(assignee, assignee.id == Ticket.assignee_id)
        .where(Ticket.tenant_id == tenant_id, Ticket.resolved_at.is_not(None))
        .order_by(Ticket.resolved_at.desc())
        .limit(limit)
    ).all():
        items.append(
            {
                "kind": "ticket_resolved",
                "title": f"{format_number(t.number)} resolved: {t.title}",
                "ticket_id": t.id,
                "actor": {"id": aid, "full_name": name} if aid else None,
                "created_at": t.resolved_at,
            }
        )
    for h, number, title, aid, name in db.execute(
        select(TicketHistory, Ticket.number, Ticket.title, User.id, User.full_name)
        .join(Ticket, Ticket.id == TicketHistory.ticket_id)
        .outerjoin(User, User.id == TicketHistory.actor_id)
        .where(TicketHistory.tenant_id == tenant_id, TicketHistory.event == "escalated")
        .order_by(TicketHistory.created_at.desc())
        .limit(limit)
    ).all():
        items.append(
            {
                "kind": "ticket_escalated",
                "title": f"{format_number(number)} escalated: {title}",
                "ticket_id": h.ticket_id,
                "actor": {"id": aid, "full_name": name} if aid else None,
                "created_at": h.created_at,
            }
        )
    for a, wf_name, uid, name in db.execute(
        select(ApprovalRequest, AutomationWorkflow.name, User.id, User.full_name)
        .join(AutomationWorkflow, AutomationWorkflow.id == ApprovalRequest.workflow_id)
        .join(User, User.id == ApprovalRequest.requested_by_id)
        .where(ApprovalRequest.tenant_id == tenant_id)
        .order_by(ApprovalRequest.created_at.desc())
        .limit(limit)
    ).all():
        items.append(
            {
                "kind": "approval_requested",
                "title": f"Approval requested: {wf_name}",
                "ticket_id": a.ticket_id,
                "actor": {"id": uid, "full_name": name},
                "created_at": a.created_at,
            }
        )
    for e, wf_name, ticket_id in db.execute(
        select(WorkflowExecution, AutomationWorkflow.name, ApprovalRequest.ticket_id)
        .join(ApprovalRequest, ApprovalRequest.id == WorkflowExecution.approval_request_id)
        .join(AutomationWorkflow, AutomationWorkflow.id == ApprovalRequest.workflow_id)
        .where(WorkflowExecution.tenant_id == tenant_id, WorkflowExecution.finished_at.is_not(None))
        .order_by(WorkflowExecution.finished_at.desc())
        .limit(limit)
    ).all():
        label = " (simulated)" if e.is_simulated else ""
        items.append(
            {
                "kind": "automation_executed",
                "title": f"Automation {e.status}{label}: {wf_name}",
                "ticket_id": ticket_id,
                "actor": None,
                "created_at": e.finished_at,
            }
        )
    items.sort(key=lambda i: i["created_at"], reverse=True)
    return items[:limit]
