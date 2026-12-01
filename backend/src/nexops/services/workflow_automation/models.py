"""Controlled automation tables: allowlisted workflows, approvals, executions, integrations.

Safety invariants enforced by the schema (and again in the application layer):
- an execution always references an approval request,
- a request cannot be approved by the user who requested it,
- integration secrets are stored only as references to a secret manager / env var name.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nexops.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, check_in

RISK_LEVELS = ("read_only", "low", "medium", "high")
APPROVAL_STATUSES = ("pending", "approved", "rejected", "expired", "cancelled")
EXECUTION_STATUSES = ("queued", "running", "succeeded", "failed", "compensated")
STEP_STATUSES = ("pending", "running", "succeeded", "failed", "skipped")
INTEGRATION_STATUSES = ("not_configured", "configured", "error", "disabled")


class AutomationWorkflow(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """An allowlisted, code-defined workflow. ``key`` must match a registered implementation."""

    __tablename__ = "automation_workflows"
    __table_args__ = (
        UniqueConstraint("tenant_id", "key"),
        CheckConstraint(check_in("risk_level", RISK_LEVELS), name="risk_level"),
    )

    key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(10), nullable=False)
    params_schema: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    required_permission: Mapped[str] = mapped_column(
        String(64), nullable=False, default="automation.request"
    )
    integration_key: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ApprovalRequest(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        CheckConstraint(check_in("status", APPROVAL_STATUSES), name="status"),
        CheckConstraint(
            "approver_id IS NULL OR approver_id <> requested_by_id", name="no_self_approval"
        ),
        CheckConstraint(
            "(status IN ('approved','rejected')) = "
            "(approver_id IS NOT NULL AND decided_at IS NOT NULL)",
            name="decision_recorded",
        ),
        Index("ix_approval_requests_tenant_status", "tenant_id", "status"),
    )

    workflow_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("automation_workflows.id", ondelete="RESTRICT"), nullable=False
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tickets.id", ondelete="SET NULL"), index=True
    )
    requested_by_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    requested_via: Mapped[str] = mapped_column(
        String(10), nullable=False, default="user"
    )  # user|copilot
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    justification: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    approver_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_comment: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)


class WorkflowExecution(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "workflow_executions"
    __table_args__ = (CheckConstraint(check_in("status", EXECUTION_STATUSES), name="status"),)

    approval_request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("approval_requests.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued")
    attempt: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_message: Mapped[str | None] = mapped_column(Text)
    # True when the target was the simulated IT environment (always labelled in the UI).
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False)


class ExecutionStep(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "execution_steps"
    __table_args__ = (
        UniqueConstraint("execution_id", "position"),
        CheckConstraint(check_in("status", STEP_STATUSES), name="status"),
    )

    execution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_executions.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    output: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Integration(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "integrations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "key"),
        CheckConstraint(check_in("status", INTEGRATION_STATUSES), name="status"),
    )

    key: Mapped[str] = mapped_column(String(64), nullable=False)  # simulated_env, smtp, gemini...
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="not_configured")
    # Non-secret settings only (hosts, model names). Secrets are env var / secret-manager refs.
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    secret_refs: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False, default=dict)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
