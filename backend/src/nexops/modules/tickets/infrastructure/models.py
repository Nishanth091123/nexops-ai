"""Ticket, category, assignment group and SLA tables."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from nexops.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, check_in
from nexops.modules.tickets.domain.constants import (
    Priority,
    Severity,
    TicketLinkType,
    TicketSource,
    TicketStatus,
)

_STATUSES = tuple(s.value for s in TicketStatus)
_PRIORITIES = tuple(p.value for p in Priority)
_SEVERITIES = tuple(s.value for s in Severity)
_SOURCES = tuple(s.value for s in TicketSource)
_LINKS = tuple(t.value for t in TicketLinkType)


class TicketCategory(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """Categories and subcategories (a subcategory has ``parent_id``)."""

    __tablename__ = "ticket_categories"
    __table_args__ = (UniqueConstraint("tenant_id", "parent_id", "name"),)

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ticket_categories.id", ondelete="RESTRICT"), index=True
    )
    description: Mapped[str | None] = mapped_column(Text)
    default_group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("assignment_groups.id", ondelete="SET NULL")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


assignment_group_members = Table(
    "assignment_group_members",
    Base.metadata,
    Column(
        "group_id",
        UUID(as_uuid=True),
        ForeignKey("assignment_groups.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "user_id", UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    ),
)


class AssignmentGroup(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "assignment_groups"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class SlaPolicy(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """Response and resolution targets per priority (24x7 clock in the 7-day scope)."""

    __tablename__ = "sla_policies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "priority"),
        CheckConstraint(check_in("priority", _PRIORITIES), name="priority"),
        CheckConstraint("response_minutes > 0 AND resolution_minutes > 0", name="positive"),
        CheckConstraint(
            "response_minutes <= resolution_minutes", name="response_before_resolution"
        ),
    )

    priority: Mapped[str] = mapped_column(String(2), nullable=False)
    response_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    resolution_minutes: Mapped[int] = mapped_column(Integer, nullable=False)


class Ticket(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "tickets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number"),
        CheckConstraint(check_in("status", _STATUSES), name="status"),
        CheckConstraint(check_in("priority", _PRIORITIES), name="priority"),
        CheckConstraint(check_in("severity", _SEVERITIES), name="severity"),
        CheckConstraint(check_in("source", _SOURCES), name="source"),
        CheckConstraint(
            "urgency_score IS NULL OR (urgency_score >= 0 AND urgency_score <= 1)",
            name="urgency_range",
        ),
        Index("ix_tickets_tenant_status_created", "tenant_id", "status", "created_at"),
        Index("ix_tickets_tenant_assignee_status", "tenant_id", "assignee_id", "status"),
    )

    # Human-friendly number, unique per tenant (shown as PD-000123).
    number: Mapped[int] = mapped_column(BigInteger, Identity(start=1000), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=TicketStatus.NEW.value)
    priority: Mapped[str] = mapped_column(String(2), nullable=False, default=Priority.P3.value)
    severity: Mapped[str] = mapped_column(String(10), nullable=False, default=Severity.MEDIUM.value)
    source: Mapped[str] = mapped_column(
        String(10), nullable=False, default=TicketSource.PORTAL.value
    )

    requester_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    assignment_group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("assignment_groups.id", ondelete="SET NULL"), index=True
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ticket_categories.id", ondelete="SET NULL"), index=True
    )
    subcategory_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ticket_categories.id", ondelete="SET NULL")
    )
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL")
    )

    # AI-derived fields; ``*_set_by`` records whether a human or the AI set the value.
    urgency_score: Mapped[float | None] = mapped_column()
    entities: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    category_set_by: Mapped[str | None] = mapped_column(String(8))
    priority_set_by: Mapped[str | None] = mapped_column(String(8))

    # SLA timers (24x7 in the 7-day scope; business calendars are a later phase).
    response_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sla_paused_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sla_paused_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sla_breached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    resolution_notes: Mapped[str | None] = mapped_column(Text)
    escalation_level: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    # Expected fix date the engineer gives the requester (shown in the employee portal).
    eta_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Marks rows created by the synthetic data generator, so demo data is always identifiable.
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class TicketComment(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "ticket_comments"

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # Internal notes are visible only to users with ``ticket.note.internal``.
    is_internal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_ai_generated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class TicketAttachment(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "ticket_attachments"
    __table_args__ = (CheckConstraint("size_bytes > 0", name="size_positive"),)

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # Random object-storage key; never derived from the user's filename.
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class TicketHistory(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """Append-only change log for a ticket (field changes, assignments, escalations)."""

    __tablename__ = "ticket_history"
    __table_args__ = (Index("ix_ticket_history_ticket_created", "ticket_id", "created_at"),)

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    actor_type: Mapped[str] = mapped_column(String(8), nullable=False, default="user")
    event: Mapped[str] = mapped_column(String(40), nullable=False)
    field: Mapped[str | None] = mapped_column(String(40))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TicketLink(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "ticket_links"
    __table_args__ = (
        UniqueConstraint("source_ticket_id", "target_ticket_id", "link_type"),
        CheckConstraint(check_in("link_type", _LINKS), name="link_type"),
        CheckConstraint("source_ticket_id <> target_ticket_id", name="not_self"),
    )

    source_ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    link_type: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by: Mapped[str] = mapped_column(String(8), nullable=False, default="user")
    similarity: Mapped[float | None] = mapped_column()


class SatisfactionRating(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "satisfaction_ratings"
    __table_args__ = (
        UniqueConstraint("ticket_id"),
        CheckConstraint("score BETWEEN 1 AND 5", name="score_range"),
    )

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    rated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    score: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)


PART_REQUEST_STATUSES = ("requested", "approved", "rejected", "ordered", "received", "cancelled")
OPEN_PART_STATUSES = ("requested", "approved", "ordered")


class PartRequest(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """A spare part or material an engineer needs to fix a ticket; approved by a manager."""

    __tablename__ = "part_requests"
    __table_args__ = (
        CheckConstraint(check_in("status", PART_REQUEST_STATUSES), name="status"),
        CheckConstraint("quantity > 0 AND quantity <= 1000", name="quantity"),
        CheckConstraint("estimated_cost IS NULL OR estimated_cost >= 0", name="cost"),
        # Nobody approves their own request (also checked in code with a clear message).
        CheckConstraint(
            "decided_by_id IS NULL OR decided_by_id <> requested_by_id", name="no_self_approval"
        ),
        Index("ix_part_requests_tenant_status", "tenant_id", "status"),
    )

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requested_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    item: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    estimated_cost: Mapped[int | None] = mapped_column(Integer)  # whole currency units
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="requested")
    decided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)


class ResolutionReport(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """What was wrong and how it was fixed, written for management (one per ticket)."""

    __tablename__ = "resolution_reports"
    __table_args__ = (
        UniqueConstraint("ticket_id"),
        CheckConstraint("time_spent_minutes IS NULL OR time_spent_minutes >= 0", name="time_spent"),
    )

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    root_cause: Mapped[str | None] = mapped_column(Text)
    fix: Mapped[str] = mapped_column(Text, nullable=False)
    parts_used: Mapped[str | None] = mapped_column(Text)
    time_spent_minutes: Mapped[int | None] = mapped_column(Integer)
    # True while the text is an unreviewed AI draft; saving by a person sets it to False.
    ai_drafted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
