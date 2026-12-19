"""Approval-gated automation: request, approve or reject, execute in the simulated environment.

Rules (ADR 0003), enforced here and, where possible, by the database too:
- Only catalogue workflows run, with parameters validated by their typed model.
- Nothing that changes state runs without a recorded human approval. Read-only workflows are
  approved automatically and marked ``auto_approved``.
- Nobody approves their own request (also a CHECK constraint). High-risk workflows need an
  approver with ``automation.configure``.
- Pending requests expire after ``APPROVAL_TTL_HOURS``.
- Every request, decision, run and retry is written to the audit log, and the people involved
  are notified. Executions are always labelled ``is_simulated``.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from nexops.ai_platform.models import AiConversation, AiMessage
from nexops.api.deps import Principal
from nexops.core.config import get_settings
from nexops.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from nexops.core.invariants import present
from nexops.modules.audit.application.service import record as audit
from nexops.modules.notifications.application.service import notify
from nexops.modules.tickets.application.service import _users_with_permission
from nexops.modules.tickets.infrastructure.models import Ticket, TicketHistory
from nexops.services.workflow_automation import catalogue, sim_env
from nexops.services.workflow_automation.models import (
    ApprovalRequest,
    AutomationWorkflow,
    ExecutionStep,
    WorkflowExecution,
)

log = structlog.get_logger(__name__)

INTEGRATION_KEY = "simulated_env"
MAX_ATTEMPTS = 3


def _now() -> datetime:
    return datetime.now(UTC)


# ------------------------------------------------------------------ catalogue sync


def sync_workflows(db: Session, tenant_id: uuid.UUID) -> dict[str, AutomationWorkflow]:
    """Make the tenant's workflow rows match the code catalogue (keeps the enabled flag)."""
    rows = {
        w.key: w
        for w in db.scalars(
            select(AutomationWorkflow).where(AutomationWorkflow.tenant_id == tenant_id)
        )
    }
    for key, d in catalogue.WORKFLOWS.items():
        row = rows.get(key)
        if row is None:
            row = AutomationWorkflow(tenant_id=tenant_id, key=key, enabled=True)
            db.add(row)
            rows[key] = row
        row.name, row.description, row.risk_level = d.name, d.description, d.risk_level
        row.params_schema = d.params_schema()
        row.requires_approval = d.requires_approval
        row.required_permission = "automation.request"
        row.integration_key = INTEGRATION_KEY
    for key, row in rows.items():
        if key not in catalogue.WORKFLOWS:  # removed from code: can never run again
            row.enabled = False
    sim_env.ensure(db, tenant_id)
    db.flush()
    return rows


def set_enabled(
    db: Session, p: Principal, workflow_id: uuid.UUID, enabled: bool
) -> AutomationWorkflow:
    wf = db.get(AutomationWorkflow, workflow_id)
    if wf is None or wf.tenant_id != p.tenant_id:
        raise NotFound("Workflow not found.")
    if enabled and wf.key not in catalogue.WORKFLOWS:
        raise Conflict("This workflow no longer exists in code and cannot be enabled.")
    if wf.enabled != enabled:
        audit(
            db,
            tenant_id=p.tenant_id,
            actor_id=p.id,
            action="automation.workflow_" + ("enabled" if enabled else "disabled"),
            entity_type="automation_workflow",
            entity_id=wf.id,
            before={"enabled": wf.enabled},
            after={"enabled": enabled},
        )
        wf.enabled = enabled
    return wf


# ------------------------------------------------------------------ requests


def _idem(tenant_id: uuid.UUID, user_id: uuid.UUID, key: str) -> str:
    return hashlib.sha256(f"{tenant_id}:{user_id}:{key}".encode()).hexdigest()


def _history(
    db: Session, req: ApprovalRequest, event: str, value: str, actor: uuid.UUID | None
) -> None:
    if req.ticket_id is None:
        return
    db.add(
        TicketHistory(
            tenant_id=req.tenant_id,
            ticket_id=req.ticket_id,
            actor_id=actor,
            actor_type="user" if actor else "system",
            event=event,
            field="automation",
            old_value=None,
            new_value=value[:500],
            created_at=_now(),
        )
    )


def _link(req: ApprovalRequest) -> str:
    return f"/automation/requests/{req.id}"


def _approvers(db: Session, tenant_id: uuid.UUID, d: catalogue.WorkflowDef) -> list[uuid.UUID]:
    return _users_with_permission(db, tenant_id, d.approver_permission)


def request(
    db: Session,
    p: Principal,
    *,
    workflow_key: str,
    params: dict[str, Any],
    justification: str,
    ticket_id: uuid.UUID | None = None,
    copilot_message_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
) -> tuple[ApprovalRequest, WorkflowExecution | None, bool]:
    """Create a request. Returns (request, execution to dispatch or None, created)."""
    d = catalogue.get(workflow_key)
    rows = sync_workflows(db, p.tenant_id)
    wf = rows[d.key]
    if not wf.enabled:
        raise Conflict("This workflow is disabled by an administrator.")
    if not p.can(wf.required_permission):
        raise Forbidden("You do not have permission to request this workflow.")

    idem = _idem(p.tenant_id, p.id, idempotency_key or uuid.uuid4().hex)
    if idempotency_key and (
        existing := db.scalar(
            select(ApprovalRequest).where(ApprovalRequest.idempotency_key == idem)
        )
    ):
        return existing, None, False

    parsed = d.parse(params)
    d.check_targets(db, p.tenant_id, parsed)
    clean = parsed.model_dump(mode="json")

    if ticket_id is not None:
        t = db.get(Ticket, ticket_id)
        if (
            t is None
            or t.tenant_id != p.tenant_id
            or not (p.can("ticket.read.all") or t.requester_id == p.id)
        ):
            raise ValidationFailed(
                "Ticket not found.", details=[{"field": "ticket_id", "issue": "not found"}]
            )
    via = "user"
    if copilot_message_id is not None:
        owner = db.scalar(
            select(AiConversation.user_id)
            .join(AiMessage, AiMessage.conversation_id == AiConversation.id)
            .where(AiMessage.id == copilot_message_id, AiMessage.tenant_id == p.tenant_id)
        )
        if owner != p.id:
            raise ValidationFailed(
                "Copilot message not found.",
                details=[{"field": "copilot_message_id", "issue": "not found"}],
            )
        via = "copilot"

    now = _now()
    req = ApprovalRequest(
        id=uuid.uuid4(),
        tenant_id=p.tenant_id,
        workflow_id=wf.id,
        ticket_id=ticket_id,
        requested_by_id=p.id,
        requested_via=via,
        params=clean,
        justification=justification,
        status="pending",
        expires_at=now + timedelta(hours=get_settings().approval_ttl_hours),
        idempotency_key=idem,
        copilot_message_id=copilot_message_id,
    )
    db.add(req)
    audit(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="automation.requested",
        entity_type="approval_request",
        entity_id=req.id,
        after={"workflow": d.key, "params": clean, "risk": d.risk_level, "via": via},
    )
    _history(db, req, "automation_requested", f"{d.name} requested", p.id)

    execution = None
    if not d.requires_approval:
        req.status, req.auto_approved, req.decided_at = "approved", True, now
        req.decision_comment = "Read-only workflow: approved automatically (changes nothing)."
        execution = _new_execution(db, req, attempt=1)
        audit(
            db,
            tenant_id=p.tenant_id,
            actor_type="system",
            action="automation.auto_approved",
            entity_type="approval_request",
            entity_id=req.id,
            after={"workflow": d.key},
        )
    else:
        notify(
            db,
            tenant_id=p.tenant_id,
            user_ids=_approvers(db, p.tenant_id, d),
            kind="automation_approval",
            title=f"Approval needed: {d.name} ({d.risk_level} risk)",
            body=justification[:300],
            link=_link(req),
            exclude=p.id,
        )
    db.flush()
    return req, execution, True


def _pending(
    db: Session, p: Principal, request_id: uuid.UUID
) -> tuple[ApprovalRequest, catalogue.WorkflowDef]:
    req = db.get(ApprovalRequest, request_id, with_for_update=True)
    if req is None or req.tenant_id != p.tenant_id:
        raise NotFound("Request not found.")
    wf = db.get(AutomationWorkflow, req.workflow_id)
    wf = present(wf, "wf")
    d = catalogue.get(wf.key)
    if req.status == "pending" and req.expires_at <= _now():
        _expire(db, req)
        db.commit()
        raise Conflict("This request has expired. Ask for it again if it is still needed.")
    if req.status != "pending":
        raise Conflict(f"This request is already {req.status}.")
    return req, d


def approve(
    db: Session, p: Principal, request_id: uuid.UUID, comment: str | None
) -> tuple[ApprovalRequest, WorkflowExecution]:
    req, d = _pending(db, p, request_id)
    if req.requested_by_id == p.id:
        raise Forbidden("You cannot approve your own request.")
    if not p.can(d.approver_permission):
        raise Forbidden("High-risk workflows need an approver who can configure automation.")
    wf = db.get(AutomationWorkflow, req.workflow_id)
    if wf is None or not wf.enabled:
        raise Conflict("This workflow is disabled by an administrator.")
    req.status, req.approver_id, req.decided_at = "approved", p.id, _now()
    req.decision_comment = comment
    execution = _new_execution(db, req, attempt=1)
    audit(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="automation.approved",
        entity_type="approval_request",
        entity_id=req.id,
        after={"workflow": d.key, "params": req.params, "comment": comment},
    )
    notify(
        db,
        tenant_id=p.tenant_id,
        user_ids=[req.requested_by_id],
        kind="automation_decision",
        title=f"Approved: {d.name}",
        body=comment,
        link=_link(req),
    )
    _history(db, req, "automation_approved", f"{d.name} approved", p.id)
    db.flush()
    return req, execution


def reject(db: Session, p: Principal, request_id: uuid.UUID, comment: str) -> ApprovalRequest:
    req, d = _pending(db, p, request_id)
    if req.requested_by_id == p.id:
        raise Forbidden("You cannot decide on your own request. Cancel it instead.")
    if not p.can(d.approver_permission):
        raise Forbidden("High-risk workflows need an approver who can configure automation.")
    req.status, req.approver_id, req.decided_at = "rejected", p.id, _now()
    req.decision_comment = comment
    audit(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="automation.rejected",
        entity_type="approval_request",
        entity_id=req.id,
        after={"workflow": d.key, "comment": comment},
    )
    notify(
        db,
        tenant_id=p.tenant_id,
        user_ids=[req.requested_by_id],
        kind="automation_decision",
        title=f"Rejected: {d.name}",
        body=comment,
        link=_link(req),
    )
    _history(db, req, "automation_rejected", f"{d.name} rejected", p.id)
    return req


def cancel(db: Session, p: Principal, request_id: uuid.UUID) -> ApprovalRequest:
    req, d = _pending(db, p, request_id)
    if req.requested_by_id != p.id:
        raise Forbidden("Only the requester can cancel a request.")
    req.status = "cancelled"
    audit(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="automation.cancelled",
        entity_type="approval_request",
        entity_id=req.id,
        after={"workflow": d.key},
    )
    _history(db, req, "automation_cancelled", f"{d.name} cancelled", p.id)
    return req


def _expire(db: Session, req: ApprovalRequest) -> None:
    req.status = "expired"
    audit(
        db,
        tenant_id=req.tenant_id,
        actor_type="system",
        action="automation.expired",
        entity_type="approval_request",
        entity_id=req.id,
    )
    notify(
        db,
        tenant_id=req.tenant_id,
        user_ids=[req.requested_by_id],
        kind="automation_decision",
        title="Automation request expired without a decision",
        link=_link(req),
    )


def expire_pending(db: Session) -> int:
    stale = list(
        db.scalars(
            select(ApprovalRequest)
            .where(ApprovalRequest.status == "pending", ApprovalRequest.expires_at <= _now())
            .with_for_update(skip_locked=True)
        )
    )
    for req in stale:
        _expire(db, req)
    db.commit()
    return len(stale)


# ------------------------------------------------------------------ execution


def _new_execution(db: Session, req: ApprovalRequest, attempt: int) -> WorkflowExecution:
    wf = db.get(AutomationWorkflow, req.workflow_id)
    wf = present(wf, "wf")
    d = catalogue.get(wf.key)
    ex = WorkflowExecution(
        id=uuid.uuid4(),
        tenant_id=req.tenant_id,
        approval_request_id=req.id,
        status="queued",
        attempt=attempt,
        is_simulated=True,
    )
    db.add(ex)
    db.flush()
    for i, (name, _) in enumerate(d.steps, start=1):
        db.add(
            ExecutionStep(
                tenant_id=req.tenant_id, execution_id=ex.id, position=i, name=name, status="pending"
            )
        )
    return ex


def retry(db: Session, p: Principal, execution_id: uuid.UUID) -> WorkflowExecution:
    ex = db.get(WorkflowExecution, execution_id, with_for_update=True)
    if ex is None or ex.tenant_id != p.tenant_id:
        raise NotFound("Execution not found.")
    req = db.get(ApprovalRequest, ex.approval_request_id)
    req = present(req, "req")
    latest = db.scalar(
        select(WorkflowExecution)
        .where(WorkflowExecution.approval_request_id == req.id)
        .order_by(WorkflowExecution.attempt.desc())
        .limit(1)
    )
    if ex.status != "failed" or latest is None or latest.id != ex.id:
        raise Conflict("Only the latest failed execution can be retried.")
    if ex.attempt >= MAX_ATTEMPTS:
        raise Conflict(f"This request already ran {MAX_ATTEMPTS} times. Create a new request.")
    wf = db.get(AutomationWorkflow, req.workflow_id)
    wf = present(wf, "wf")
    d = catalogue.get(wf.key)
    if not p.can(d.approver_permission):
        raise Forbidden("You do not have permission to retry this workflow.")
    if not wf.enabled:
        raise Conflict("This workflow is disabled by an administrator.")
    new = _new_execution(db, req, attempt=ex.attempt + 1)
    audit(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="automation.retried",
        entity_type="workflow_execution",
        entity_id=new.id,
        after={"workflow": d.key, "attempt": new.attempt, "previous": str(ex.id)},
    )
    db.flush()
    return new


def run_execution(db: Session, execution_id: uuid.UUID) -> None:
    """Run the steps of a queued execution. Safe to call twice: only ``queued`` runs."""
    claimed = db.execute(
        update(WorkflowExecution)
        .where(WorkflowExecution.id == execution_id, WorkflowExecution.status == "queued")
        .values(status="running", started_at=_now())
        .returning(WorkflowExecution.id)
    ).first()
    db.commit()
    if claimed is None:
        return
    ex = db.get(WorkflowExecution, execution_id)
    ex = present(ex, "ex")
    req = db.get(ApprovalRequest, ex.approval_request_id)
    req = present(req, "req")
    if req.status != "approved":  # defence in depth: the schema already requires an approval
        ex.status, ex.error_message, ex.finished_at = "failed", "Request is not approved.", _now()
        db.commit()
        return
    wf = db.get(AutomationWorkflow, req.workflow_id)
    wf = present(wf, "wf")
    d = catalogue.get(wf.key)
    steps = list(
        db.scalars(
            select(ExecutionStep)
            .where(ExecutionStep.execution_id == ex.id)
            .order_by(ExecutionStep.position)
        )
    )
    ctx = catalogue.Context(db=db, tenant_id=ex.tenant_id, params=dict(req.params))
    failed: str | None = None
    for step, (_, fn) in zip(steps, d.steps, strict=True):
        if failed:
            step.status = "skipped"
            continue
        step.status, step.started_at = "running", _now()
        try:
            step.output = fn(ctx)
            step.status = "succeeded"
        except catalogue.StepFailed as exc:
            step.output, step.status, failed = str(exc), "failed", str(exc)
        except Exception:  # an unexpected bug must not leave the execution "running"
            log.exception("automation_step_crashed", execution_id=str(ex.id), step=step.name)
            failed = "Unexpected error in this step. See the server log."
            step.output, step.status = failed, "failed"
        step.finished_at = _now()
        db.flush()
    ex.status = "failed" if failed else "succeeded"
    ex.error_message = failed
    ex.result = {**ctx.result, "simulated": True}
    ex.finished_at = _now()
    audit(
        db,
        tenant_id=ex.tenant_id,
        actor_type="system",
        action="automation.executed",
        entity_type="workflow_execution",
        entity_id=ex.id,
        after={
            "workflow": d.key,
            "status": ex.status,
            "attempt": ex.attempt,
            "simulated": True,
            "error": failed,
        },
    )
    label = f"{d.name} (simulated) {ex.status}"
    notify(
        db,
        tenant_id=ex.tenant_id,
        user_ids=[req.requested_by_id, req.approver_id],
        kind="automation_result",
        title=label[:1].upper() + label[1:],
        body=failed,
        link=_link(req),
    )
    _history(db, req, "automation_executed", label + (f": {failed}" if failed else ""), None)
    db.commit()
    log.info("automation_executed", workflow=d.key, status=ex.status, attempt=ex.attempt)
