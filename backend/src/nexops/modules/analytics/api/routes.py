"""/dashboard/* and /analytics/export endpoints."""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Iterator
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import aliased

from nexops.api.deps import DbSession, Principal, require
from nexops.modules.analytics.application import dashboard
from nexops.modules.audit.application import service as audit
from nexops.modules.identity.infrastructure.models import User
from nexops.modules.tickets.api.schemas import UserRef
from nexops.modules.tickets.domain.sla import format_number, sla_state
from nexops.modules.tickets.infrastructure.models import (
    AssignmentGroup,
    SatisfactionRating,
    Ticket,
    TicketCategory,
)

router = APIRouter(tags=["Dashboard"])
Viewer = Annotated[Principal, Depends(require("dashboard.view"))]
Analyst = Annotated[Principal, Depends(require("analytics.view"))]
RangeKey = Literal["7d", "30d", "90d"]


class Kpi(BaseModel):
    value: float | None
    previous: float | None
    unit: Literal["count", "percent", "hours", "score"]


class DashboardSummary(BaseModel):
    range: str
    total: Kpi
    open: Kpi
    resolved: Kpi
    avg_resolution_hours: Kpi
    sla_compliance: Kpi
    satisfaction: Kpi
    pending_approvals: int
    contains_synthetic: bool


class TrendPoint(BaseModel):
    date: date
    created: int
    resolved: int


class CategoryShare(BaseModel):
    category: str
    count: int
    share: float


class WorkloadRow(BaseModel):
    name: str
    kind: Literal["engineer", "group"]
    open: int
    at_risk: int
    avg_age_hours: float | None


class ActivityItem(BaseModel):
    kind: Literal[
        "ticket_created",
        "ticket_resolved",
        "ticket_escalated",
        "approval_requested",
        "automation_executed",
    ]
    title: str
    ticket_id: uuid.UUID | None
    actor: UserRef | None
    created_at: datetime


@router.get("/dashboard/summary", operation_id="getDashboardSummary")
def get_summary(p: Viewer, db: DbSession, range: RangeKey = "30d") -> DashboardSummary:
    return DashboardSummary.model_validate(dashboard.summary(db, p.tenant_id, range))


@router.get("/dashboard/trends", operation_id="getDashboardTrends")
def get_trends(p: Viewer, db: DbSession, range: RangeKey = "30d") -> list[TrendPoint]:
    return [TrendPoint.model_validate(r) for r in dashboard.trends(db, p.tenant_id, range)]


@router.get("/dashboard/categories", operation_id="getDashboardCategories")
def get_categories(p: Viewer, db: DbSession, range: RangeKey = "30d") -> list[CategoryShare]:
    return [CategoryShare.model_validate(r) for r in dashboard.categories(db, p.tenant_id, range)]


@router.get("/dashboard/workload", operation_id="getDashboardWorkload")
def get_workload(p: Viewer, db: DbSession) -> list[WorkloadRow]:
    return [WorkloadRow.model_validate(r) for r in dashboard.workload(db, p.tenant_id)]


class BreakdownRow(BaseModel):
    id: uuid.UUID
    name: str
    open: int
    at_risk: int
    breached: int
    resolved: int
    p1_open: int


class DashboardBreakdown(BaseModel):
    departments: list[BreakdownRow]
    groups: list[BreakdownRow]


class CriticalTicket(BaseModel):
    id: uuid.UUID
    number: str
    title: str
    priority: str
    status: str
    reasons: list[Literal["p1", "breached", "stale"]]
    assignment_group: str | None
    assignee: str | None
    created_at: datetime
    resolution_due_at: datetime | None


class CriticalIssues(BaseModel):
    p1_open: int
    breached: int
    stale: int
    total: int
    stale_days: int
    items: list[CriticalTicket]


@router.get("/dashboard/breakdown", operation_id="getDashboardBreakdown")
def get_breakdown(p: Viewer, db: DbSession, range: RangeKey = "30d") -> DashboardBreakdown:
    return DashboardBreakdown.model_validate(dashboard.breakdown(db, p.tenant_id, range))


@router.get("/dashboard/critical", operation_id="getDashboardCritical")
def get_critical(
    p: Viewer, db: DbSession, limit: Annotated[int, Query(ge=1, le=50)] = 20
) -> CriticalIssues:
    return CriticalIssues.model_validate(dashboard.critical(db, p.tenant_id, limit))


@router.get("/dashboard/activity", operation_id="getDashboardActivity")
def get_activity(
    p: Viewer, db: DbSession, limit: Annotated[int, Query(ge=1, le=100)] = 25
) -> list[ActivityItem]:
    return [ActivityItem.model_validate(r) for r in dashboard.activity(db, p.tenant_id, limit)]


_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: object) -> str:
    """Neutralise spreadsheet formulas (CSV injection) by prefixing a single quote."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_START) else text


EXPORT_COLUMNS = [
    "number",
    "title",
    "status",
    "priority",
    "severity",
    "category",
    "subcategory",
    "assignment_group",
    "assignee",
    "created_at",
    "first_response_at",
    "resolved_at",
    "resolution_due_at",
    "sla_state",
    "rating",
    "is_synthetic",
]


@router.get("/analytics/export", operation_id="exportTickets", response_class=StreamingResponse)
def export_tickets(
    p: Analyst, db: DbSession, format: Literal["csv"], range: RangeKey = "30d"
) -> StreamingResponse:
    window = dashboard.Window.for_range(range)
    sub, assignee = aliased(TicketCategory), aliased(User)
    rows = db.execute(
        select(
            Ticket,
            TicketCategory.name,
            sub.name,
            AssignmentGroup.name,
            assignee.full_name,
            SatisfactionRating.score,
        )
        .outerjoin(TicketCategory, TicketCategory.id == Ticket.category_id)
        .outerjoin(sub, sub.id == Ticket.subcategory_id)
        .outerjoin(AssignmentGroup, AssignmentGroup.id == Ticket.assignment_group_id)
        .outerjoin(assignee, assignee.id == Ticket.assignee_id)
        .outerjoin(SatisfactionRating, SatisfactionRating.ticket_id == Ticket.id)
        .where(Ticket.tenant_id == p.tenant_id, Ticket.created_at >= window.start)
        .order_by(Ticket.created_at)
    ).all()
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="analytics.exported",
        entity_type="ticket",
        after={"range": range, "rows": len(rows)},
    )
    db.commit()

    def generate() -> Iterator[str]:
        buf = io.StringIO()
        writer = csv.writer(buf)
        if any(t.is_synthetic for t, *_ in rows):
            buf.write(
                "# Contains SYNTHETIC DEMO DATA (is_synthetic=true rows are not real tickets)\n"
            )
        writer.writerow(EXPORT_COLUMNS)
        for t, cat, subcat, group, assignee_name, rating in rows:
            writer.writerow(
                [
                    csv_safe(v)
                    for v in (
                        format_number(t.number),
                        t.title,
                        t.status,
                        t.priority,
                        t.severity,
                        cat,
                        subcat,
                        group,
                        assignee_name,
                        t.created_at.isoformat(),
                        t.first_response_at.isoformat() if t.first_response_at else "",
                        t.resolved_at.isoformat() if t.resolved_at else "",
                        t.resolution_due_at.isoformat() if t.resolution_due_at else "",
                        sla_state(t, window.end),
                        rating,
                        str(t.is_synthetic).lower(),
                    )
                ]
            )
            if buf.tell() > 64 * 1024:
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate()
        yield buf.getvalue()

    filename = f"nexops-tickets-{range}-{window.end.date().isoformat()}.csv"
    return StreamingResponse(
        generate(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
