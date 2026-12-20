"""Build ticket API models with batched lookups (no N+1 queries)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexops.ai_platform.models import IncidentPrediction, ModelVersion
from nexops.core.invariants import present
from nexops.modules.identity.infrastructure.models import Department, User
from nexops.modules.tickets.api.schemas import (
    AttachmentOut,
    CategoryRef,
    CommentOut,
    SlaFeatureOut,
    SlaRiskOut,
    TicketDetail,
    TicketSummary,
    UserRef,
)
from nexops.modules.tickets.domain.sla import format_number, sla_state
from nexops.modules.tickets.infrastructure.models import (
    AssignmentGroup,
    SatisfactionRating,
    Ticket,
    TicketAttachment,
    TicketCategory,
    TicketComment,
)


class Lookup:
    """Names of users, categories and groups referenced by a batch of tickets."""

    def __init__(
        self,
        db: Session,
        tickets: Iterable[Ticket],
        extra_user_ids: Iterable[uuid.UUID | None] = (),
    ) -> None:
        tickets = list(tickets)
        user_ids = {t.requester_id for t in tickets} | {
            t.assignee_id for t in tickets if t.assignee_id
        }
        user_ids |= {u for u in extra_user_ids if u}
        cat_ids = {c for t in tickets for c in (t.category_id, t.subcategory_id) if c}
        group_ids = {t.assignment_group_id for t in tickets if t.assignment_group_id}
        from nexops.ml.predict import risk_scores
        from nexops.services.ticket_intelligence.service import latest_confidence

        self.ai_confidence = latest_confidence(db, [t.id for t in tickets])
        self.sla_risk = risk_scores(db, [t.id for t in tickets])
        self.users = (
            {
                u.id: u.full_name
                for u in db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids)))
            }
            if user_ids
            else {}
        )
        self.categories = (
            {
                c.id: c.name
                for c in db.execute(
                    select(TicketCategory.id, TicketCategory.name).where(
                        TicketCategory.id.in_(cat_ids)
                    )
                )
            }
            if cat_ids
            else {}
        )
        self.groups = (
            {
                g.id: g.name
                for g in db.execute(
                    select(AssignmentGroup.id, AssignmentGroup.name).where(
                        AssignmentGroup.id.in_(group_ids)
                    )
                )
            }
            if group_ids
            else {}
        )

    def user(self, user_id: uuid.UUID | None) -> UserRef | None:
        if user_id is None:
            return None
        return UserRef(id=user_id, full_name=self.users.get(user_id, "Deleted user"))

    def category(self, category_id: uuid.UUID | None) -> CategoryRef | None:
        if category_id is None or category_id not in self.categories:
            return None
        return CategoryRef(id=category_id, name=self.categories[category_id])

    def group(self, group_id: uuid.UUID | None) -> CategoryRef | None:
        if group_id is None or group_id not in self.groups:
            return None
        return CategoryRef(id=group_id, name=self.groups[group_id])


def summary(t: Ticket, lk: Lookup, now: datetime | None = None) -> TicketSummary:
    requester = lk.user(t.requester_id)
    requester = present(requester, "requester")
    return TicketSummary(
        id=t.id,
        number=format_number(t.number),
        title=t.title,
        status=t.status,
        priority=t.priority,
        severity=t.severity,
        category=lk.category(t.category_id),
        requester=requester,
        assignee=lk.user(t.assignee_id),
        assignment_group=lk.group(t.assignment_group_id),
        created_at=t.created_at,
        resolution_due_at=t.resolution_due_at,
        sla_state=sla_state(t, now or datetime.now(UTC)),
        # Probability of breaching the resolution SLA from the trained model; null when the
        # ticket is not scored (no model yet, closed, paused, or already past its deadline).
        sla_risk_score=risk.score if (risk := lk.sla_risk.get(t.id)) else None,
        # Confidence of the newest AI classification suggestion; null when there is none.
        ai_confidence=lk.ai_confidence.get(t.id),
        is_synthetic=t.is_synthetic,
    )


def sla_risk_out(db: Session, p: IncidentPrediction) -> SlaRiskOut:
    mv = db.get(ModelVersion, p.model_version_id)
    return SlaRiskOut(
        score=p.score,
        label="at_risk" if p.label == "at_risk" else "ok",
        top_features=[SlaFeatureOut(**f) for f in p.top_features],
        model_version=f"{mv.name} v{mv.version}" if mv else "unknown",
        scored_at=p.created_at,
    )


def summaries(
    db: Session, tickets: Sequence[Ticket], *, include_predictions: bool = True
) -> list[TicketSummary]:
    """``include_predictions=False`` hides the SLA risk score (employees see SLA state only)."""
    lk = Lookup(db, tickets)
    if not include_predictions:
        lk.sla_risk = {}
    now = datetime.now(UTC)
    return [summary(t, lk, now) for t in tickets]


def detail(db: Session, t: Ticket, *, include_internal: bool) -> TicketDetail:
    comment_stmt = select(TicketComment).where(TicketComment.ticket_id == t.id)
    if not include_internal:
        comment_stmt = comment_stmt.where(TicketComment.is_internal.is_(False))
    comments = list(db.scalars(comment_stmt.order_by(TicketComment.created_at, TicketComment.id)))
    attachments = list(
        db.scalars(
            select(TicketAttachment)
            .where(TicketAttachment.ticket_id == t.id)
            .order_by(TicketAttachment.created_at)
        )
    )
    rating = db.scalar(select(SatisfactionRating.score).where(SatisfactionRating.ticket_id == t.id))
    lk = Lookup(db, [t], (c.author_id for c in comments))
    if not include_internal:  # risk scores are for IT staff, like internal notes
        lk.sla_risk = {}
    dept = db.get(Department, t.department_id) if t.department_id else None
    base = summary(t, lk)
    risk = lk.sla_risk.get(t.id)
    from nexops.modules.tickets.application.service import users_with_permission
    from nexops.modules.tickets.application.work import waiting_for_parts

    managers = set(users_with_permission(db, t.tenant_id, "ticket.read.all_groups"))

    def role(author: uuid.UUID | None) -> Literal["requester", "engineer", "manager"] | None:
        if author is None:
            return None
        if author == t.requester_id:
            return "requester"
        return "manager" if author in managers else "engineer"

    requester = db.get(User, t.requester_id)
    assignee = db.get(User, t.assignee_id) if t.assignee_id else None
    return TicketDetail(
        **base.model_dump(),
        sla_risk=sla_risk_out(db, risk) if risk else None,
        description=t.description,
        source=t.source,
        subcategory=lk.category(t.subcategory_id),
        urgency_score=t.urgency_score,
        entities=t.entities,
        category_set_by=t.category_set_by,
        priority_set_by=t.priority_set_by,
        response_due_at=t.response_due_at,
        first_response_at=t.first_response_at,
        resolved_at=t.resolved_at,
        resolution_notes=t.resolution_notes,
        escalation_level=t.escalation_level,
        rating=rating,
        department=CategoryRef(id=dept.id, name=dept.name) if dept else None,
        eta_at=t.eta_at,
        waiting_for_parts=waiting_for_parts(db, t.id),
        requester_email=requester.email if requester else None,
        assignee_email=assignee.email if assignee else None,
        comments=[
            CommentOut(
                id=c.id,
                author=lk.user(c.author_id),
                body=c.body,
                is_internal=c.is_internal,
                is_ai_generated=c.is_ai_generated,
                created_at=c.created_at,
                author_role=role(c.author_id),
            )
            for c in comments
        ],
        attachments=[
            AttachmentOut(
                id=a.id,
                filename=a.original_filename,
                content_type=a.content_type,
                size_bytes=a.size_bytes,
                created_at=a.created_at,
            )
            for a in attachments
        ],
    )
