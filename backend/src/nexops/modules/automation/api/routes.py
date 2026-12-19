"""/automation endpoints: workflow catalogue, approval requests, executions, simulated targets."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from nexops.api.deps import AppSettings, DbSession, Principal, require
from nexops.core import rate_limit
from nexops.core.errors import AppError, NotFound
from nexops.core.invariants import present
from nexops.core.pagination import decode_cursor, encode_cursor
from nexops.modules.admin.api.routes import IntegrationStatus
from nexops.modules.admin.application import integrations
from nexops.modules.audit.application.service import record as audit
from nexops.modules.identity.infrastructure.models import User
from nexops.modules.tickets.api.schemas import UserRef
from nexops.modules.tickets.domain.sla import format_number
from nexops.modules.tickets.infrastructure.models import Ticket
from nexops.services.workflow_automation import catalogue, sim_env
from nexops.services.workflow_automation import service as automation
from nexops.services.workflow_automation.models import (
    ApprovalRequest,
    AutomationWorkflow,
    ExecutionStep,
    SimAccount,
    SimHost,
    SimPrinter,
    WorkflowExecution,
)
from nexops.worker import dispatch

router = APIRouter(prefix="/automation", tags=["Automation"])
Requester = Annotated[Principal, Depends(require("automation.request"))]
Approver = Annotated[Principal, Depends(require("automation.approve"))]
Configurer = Annotated[Principal, Depends(require("automation.configure"))]

RiskLevel = Literal["read_only", "low", "medium", "high"]
RequestStatus = Literal["pending", "approved", "rejected", "expired", "cancelled"]


class WorkflowOut(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    description: str
    risk_level: RiskLevel
    params_schema: dict[str, Any]
    requires_approval: bool
    # automation.approve, or automation.configure for high-risk workflows.
    approver_permission: str
    enabled: bool
    integration: IntegrationStatus


class WorkflowUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class WorkflowRef(BaseModel):
    key: str
    name: str
    risk_level: RiskLevel


class StepOut(BaseModel):
    position: int
    name: str
    status: Literal["pending", "running", "succeeded", "failed", "skipped"]
    output: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ExecutionOut(BaseModel):
    id: uuid.UUID
    approval_request_id: uuid.UUID
    workflow: WorkflowRef
    status: Literal["queued", "running", "succeeded", "failed", "compensated"]
    attempt: int
    is_simulated: bool
    started_at: datetime | None
    finished_at: datetime | None
    result: dict[str, Any] | None
    error_message: str | None
    steps: list[StepOut]
    can_retry: bool
    created_at: datetime


class TicketRef(BaseModel):
    id: uuid.UUID
    number: str
    title: str


class ApprovalOut(BaseModel):
    id: uuid.UUID
    workflow: WorkflowRef
    ticket_id: uuid.UUID | None
    ticket: TicketRef | None
    params: dict[str, Any]
    justification: str
    status: RequestStatus
    requested_by: UserRef
    requested_via: Literal["user", "copilot"]
    approver: UserRef | None
    auto_approved: bool
    decided_at: datetime | None
    decision_comment: str | None
    execution: ExecutionOut | None
    created_at: datetime
    expires_at: datetime
    # What the current user may do with this request (the server re-checks every action).
    can_decide: bool
    can_cancel: bool


class ApprovalPage(BaseModel):
    items: list[ApprovalOut]
    next_cursor: str | None


class ExecutionPage(BaseModel):
    items: list[ExecutionOut]
    next_cursor: str | None


class RequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workflow_key: str = Field(min_length=2, max_length=64)
    params: dict[str, Any]
    justification: str = Field(min_length=5, max_length=2000)
    ticket_id: uuid.UUID | None = None
    copilot_message_id: uuid.UUID | None = None


class ApproveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    comment: str | None = Field(default=None, max_length=2000)


class RejectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    comment: str = Field(min_length=3, max_length=2000)


class SimAccountOut(BaseModel):
    email: str
    display_name: str
    locked: bool
    disabled: bool
    failed_sign_ins: int
    groups: list[str]
    password_reset_at: datetime | None


class SimHostOut(BaseModel):
    name: str
    online: bool
    services: dict[str, str]


class SimPrinterOut(BaseModel):
    name: str
    location: str
    queued_jobs: int
    status: str


class EnvironmentOut(BaseModel):
    simulated: Literal[True] = True
    accounts: list[SimAccountOut]
    hosts: list[SimHostOut]
    printers: list[SimPrinterOut]
    allowed_groups: list[str]


# ------------------------------------------------------------------ serialization


class _Out:
    """Batch lookups for a page of requests/executions (no N+1 queries)."""

    def __init__(self, db: Session, p: Principal, reqs: Sequence[ApprovalRequest]) -> None:
        self.db, self.p = db, p
        wf_ids = {r.workflow_id for r in reqs}
        self.workflows = (
            {
                w.id: w
                for w in db.scalars(
                    select(AutomationWorkflow).where(AutomationWorkflow.id.in_(wf_ids))
                )
            }
            if wf_ids
            else {}
        )
        user_ids = {r.requested_by_id for r in reqs} | {
            r.approver_id for r in reqs if r.approver_id
        }
        self.users = (
            dict(db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids))).all())
            if user_ids
            else {}
        )
        ticket_ids = {r.ticket_id for r in reqs if r.ticket_id}
        self.tickets = (
            {t.id: t for t in db.scalars(select(Ticket).where(Ticket.id.in_(ticket_ids)))}
            if ticket_ids
            else {}
        )
        req_ids = [r.id for r in reqs]
        self.latest: dict[uuid.UUID, WorkflowExecution] = {}
        for ex in db.scalars(
            select(WorkflowExecution)
            .where(WorkflowExecution.approval_request_id.in_(req_ids))
            .order_by(WorkflowExecution.attempt)
        ):
            self.latest[ex.approval_request_id] = ex  # highest attempt wins
        self.requests = {r.id: r for r in reqs}
        ex_ids = [e.id for e in self.latest.values()]
        self.steps: dict[uuid.UUID, list[ExecutionStep]] = {}
        for s in (
            db.scalars(
                select(ExecutionStep)
                .where(ExecutionStep.execution_id.in_(ex_ids))
                .order_by(ExecutionStep.position)
            )
            if ex_ids
            else []
        ):
            self.steps.setdefault(s.execution_id, []).append(s)

    def user(self, uid: uuid.UUID | None) -> UserRef | None:
        return UserRef(id=uid, full_name=self.users.get(uid, "Deleted user")) if uid else None

    def wf(self, req: ApprovalRequest) -> tuple[WorkflowRef, catalogue.WorkflowDef | None]:
        w = self.workflows[req.workflow_id]
        ref = WorkflowRef(key=w.key, name=w.name, risk_level=w.risk_level)
        return ref, catalogue.WORKFLOWS.get(w.key)

    def execution(self, ex: WorkflowExecution, is_latest: bool = True) -> ExecutionOut:
        req = self.requests[ex.approval_request_id]
        ref, d = self.wf(req)
        steps = self.steps.get(ex.id)
        if steps is None:
            steps = list(
                self.db.scalars(
                    select(ExecutionStep)
                    .where(ExecutionStep.execution_id == ex.id)
                    .order_by(ExecutionStep.position)
                )
            )
        return ExecutionOut(
            id=ex.id,
            approval_request_id=ex.approval_request_id,
            workflow=ref,
            status=ex.status,
            attempt=ex.attempt,
            is_simulated=ex.is_simulated,
            started_at=ex.started_at,
            finished_at=ex.finished_at,
            result=ex.result,
            error_message=ex.error_message,
            steps=[
                StepOut(
                    position=s.position,
                    name=s.name,
                    status=s.status,
                    output=s.output,
                    started_at=s.started_at,
                    finished_at=s.finished_at,
                )
                for s in steps
            ],
            can_retry=bool(
                is_latest
                and ex.status == "failed"
                and ex.attempt < automation.MAX_ATTEMPTS
                and d is not None
                and self.p.can(d.approver_permission)
            ),
            created_at=ex.created_at,
        )

    def request(self, r: ApprovalRequest) -> ApprovalOut:
        ref, d = self.wf(r)
        requester = self.user(r.requested_by_id)
        requester = present(requester, "requester")
        t = self.tickets.get(r.ticket_id) if r.ticket_id else None
        ex = self.latest.get(r.id)
        pending = r.status == "pending"
        return ApprovalOut(
            id=r.id,
            workflow=ref,
            ticket_id=r.ticket_id,
            ticket=TicketRef(id=t.id, number=format_number(t.number), title=t.title) if t else None,
            params=r.params,
            justification=r.justification,
            status=r.status,
            requested_by=requester,
            requested_via=r.requested_via,
            approver=self.user(r.approver_id),
            auto_approved=r.auto_approved,
            decided_at=r.decided_at,
            decision_comment=r.decision_comment,
            execution=self.execution(ex) if ex else None,
            created_at=r.created_at,
            expires_at=r.expires_at,
            can_decide=bool(
                pending
                and r.requested_by_id != self.p.id
                and d is not None
                and self.p.can(d.approver_permission)
            ),
            can_cancel=pending and r.requested_by_id == self.p.id,
        )


def _visible(p: Principal) -> Any:
    """Approvers see every request in the tenant; requesters see their own."""
    cond = ApprovalRequest.tenant_id == p.tenant_id
    if not p.can("automation.approve"):
        cond = and_(cond, ApprovalRequest.requested_by_id == p.id)
    return cond


def _get_request(db: Session, p: Principal, request_id: uuid.UUID) -> ApprovalRequest:
    r = db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == request_id, _visible(p)))
    if r is None:
        raise NotFound("Request not found.")
    return r


def _one(db: Session, p: Principal, r: ApprovalRequest) -> ApprovalOut:
    return _Out(db, p, [r]).request(r)


def _cursor(raw: str | None) -> tuple[datetime, uuid.UUID] | None:
    values = decode_cursor(raw, 2)
    if values is None:
        return None
    try:
        return datetime.fromisoformat(values[0]), uuid.UUID(values[1])
    except (ValueError, TypeError) as exc:
        raise AppError("The page cursor is not valid.", code="invalid_cursor") from exc


# ------------------------------------------------------------------ workflows


@router.get("/workflows", operation_id="listWorkflows")
def list_workflows(p: Requester, db: DbSession, settings: AppSettings) -> list[WorkflowOut]:
    rows = automation.sync_workflows(db, p.tenant_id)
    db.commit()
    integration = IntegrationStatus(**integrations.status_of("simulated_env", settings))
    order = list(catalogue.WORKFLOWS)
    return [
        WorkflowOut(
            id=w.id,
            key=w.key,
            name=w.name,
            description=w.description,
            risk_level=w.risk_level,
            params_schema=w.params_schema,
            requires_approval=w.requires_approval,
            approver_permission=catalogue.WORKFLOWS[w.key].approver_permission,
            enabled=w.enabled,
            integration=integration,
        )
        for w in sorted(rows.values(), key=lambda w: order.index(w.key))
        if w.key in catalogue.WORKFLOWS
    ]


@router.patch("/workflows/{workflow_id}", operation_id="updateWorkflow")
def update_workflow(
    workflow_id: uuid.UUID,
    body: WorkflowUpdate,
    p: Configurer,
    db: DbSession,
    settings: AppSettings,
) -> WorkflowOut:
    w = automation.set_enabled(db, p, workflow_id, body.enabled)
    db.commit()
    return WorkflowOut(
        id=w.id,
        key=w.key,
        name=w.name,
        description=w.description,
        risk_level=w.risk_level,
        params_schema=w.params_schema,
        requires_approval=w.requires_approval,
        approver_permission=catalogue.WORKFLOWS[w.key].approver_permission,
        enabled=w.enabled,
        integration=IntegrationStatus(**integrations.status_of("simulated_env", settings)),
    )


# ------------------------------------------------------------------ simulated environment


@router.get("/environment", operation_id="getSimulatedEnvironment")
def environment(p: Requester, db: DbSession) -> EnvironmentOut:
    """Current state of the simulated directory, hosts and printers (all synthetic)."""
    sim_env.ensure(db, p.tenant_id)
    db.commit()
    t = p.tenant_id
    return EnvironmentOut(
        accounts=[
            SimAccountOut.model_validate(a, from_attributes=True)
            for a in db.scalars(
                select(SimAccount).where(SimAccount.tenant_id == t).order_by(SimAccount.email)
            )
        ],
        hosts=[
            SimHostOut.model_validate(h, from_attributes=True)
            for h in db.scalars(
                select(SimHost).where(SimHost.tenant_id == t).order_by(SimHost.name)
            )
        ],
        printers=[
            SimPrinterOut.model_validate(x, from_attributes=True)
            for x in db.scalars(
                select(SimPrinter).where(SimPrinter.tenant_id == t).order_by(SimPrinter.name)
            )
        ],
        allowed_groups=list(catalogue.ALLOWED_GROUPS),
    )


@router.post("/environment/reset", operation_id="resetSimulatedEnvironment")
def reset_environment(p: Configurer, db: DbSession) -> dict[str, int]:
    """Put the simulated environment back to its starting state (for demos)."""
    rate_limit.hit(f"sim_reset:{p.tenant_id}", limit=5, window_seconds=60)
    counts = sim_env.reset(db, p.tenant_id)
    audit(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="automation.environment_reset",
        entity_type="simulated_environment",
        after=counts,
    )
    db.commit()
    return counts


# ------------------------------------------------------------------ requests


@router.get("/requests", operation_id="listApprovalRequests")
def list_requests(
    p: Requester,
    db: DbSession,
    status_: Annotated[RequestStatus | None, Query(alias="status")] = None,
    mine: bool = False,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> ApprovalPage:
    stmt = select(ApprovalRequest).where(_visible(p))
    if status_:
        stmt = stmt.where(ApprovalRequest.status == status_)
    if mine:
        stmt = stmt.where(ApprovalRequest.requested_by_id == p.id)
    if after := _cursor(cursor):
        stmt = stmt.where(
            or_(
                ApprovalRequest.created_at < after[0],
                and_(ApprovalRequest.created_at == after[0], ApprovalRequest.id < after[1]),
            )
        )
    rows = list(
        db.scalars(
            stmt.order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id.desc()).limit(
                limit + 1
            )
        )
    )
    page = rows[:limit]
    out = _Out(db, p, page)
    return ApprovalPage(
        items=[out.request(r) for r in page],
        next_cursor=encode_cursor([page[-1].created_at, page[-1].id])
        if len(rows) > limit
        else None,
    )


@router.post("/requests", operation_id="requestAutomation", status_code=status.HTTP_201_CREATED)
def create_request(
    body: RequestCreate,
    p: Requester,
    db: DbSession,
    response: Response,
    idempotency_key: Annotated[str | None, Header(max_length=64)] = None,
) -> ApprovalOut:
    rate_limit.hit(f"automation_request:{p.id}", limit=20, window_seconds=60)
    req, execution, created = automation.request(
        db,
        p,
        workflow_key=body.workflow_key,
        params=body.params,
        justification=body.justification,
        ticket_id=body.ticket_id,
        copilot_message_id=body.copilot_message_id,
        idempotency_key=idempotency_key,
    )
    db.commit()
    if not created:
        response.status_code = status.HTTP_200_OK
    if execution is not None:
        dispatch.execute_automation(str(execution.id))
        db.expire_all()
    return _one(db, p, req)


@router.get("/requests/{request_id}", operation_id="getApprovalRequest")
def get_request(request_id: uuid.UUID, p: Requester, db: DbSession) -> ApprovalOut:
    return _one(db, p, _get_request(db, p, request_id))


@router.post("/requests/{request_id}/approve", operation_id="approveRequest")
def approve(request_id: uuid.UUID, body: ApproveBody, p: Approver, db: DbSession) -> ApprovalOut:
    req, execution = automation.approve(db, p, request_id, body.comment)
    db.commit()
    dispatch.execute_automation(str(execution.id))
    db.expire_all()
    return _one(db, p, req)


@router.post("/requests/{request_id}/reject", operation_id="rejectRequest")
def reject(request_id: uuid.UUID, body: RejectBody, p: Approver, db: DbSession) -> ApprovalOut:
    req = automation.reject(db, p, request_id, body.comment)
    db.commit()
    return _one(db, p, req)


@router.post("/requests/{request_id}/cancel", operation_id="cancelRequest")
def cancel(request_id: uuid.UUID, p: Requester, db: DbSession) -> ApprovalOut:
    _get_request(db, p, request_id)
    req = automation.cancel(db, p, request_id)
    db.commit()
    return _one(db, p, req)


# ------------------------------------------------------------------ executions


@router.get("/executions", operation_id="listExecutions")
def list_executions(
    p: Requester,
    db: DbSession,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> ExecutionPage:
    stmt = (
        select(WorkflowExecution)
        .join(ApprovalRequest, ApprovalRequest.id == WorkflowExecution.approval_request_id)
        .where(_visible(p))
    )
    if after := _cursor(cursor):
        stmt = stmt.where(
            or_(
                WorkflowExecution.created_at < after[0],
                and_(WorkflowExecution.created_at == after[0], WorkflowExecution.id < after[1]),
            )
        )
    rows = list(
        db.scalars(
            stmt.order_by(WorkflowExecution.created_at.desc(), WorkflowExecution.id.desc()).limit(
                limit + 1
            )
        )
    )
    page = rows[:limit]
    reqs = list(
        db.scalars(
            select(ApprovalRequest).where(
                ApprovalRequest.id.in_({e.approval_request_id for e in page})
            )
        )
    )
    out = _Out(db, p, reqs)
    return ExecutionPage(
        items=[out.execution(e, out.latest.get(e.approval_request_id) is e) for e in page],
        next_cursor=encode_cursor([page[-1].created_at, page[-1].id])
        if len(rows) > limit
        else None,
    )


@router.get("/executions/{execution_id}", operation_id="getExecution")
def get_execution(execution_id: uuid.UUID, p: Requester, db: DbSession) -> ExecutionOut:
    ex = db.get(WorkflowExecution, execution_id)
    if ex is None:
        raise NotFound("Execution not found.")
    req = _get_request(db, p, ex.approval_request_id)
    out = _Out(db, p, [req])
    return out.execution(ex, out.latest.get(req.id) is ex)


@router.post(
    "/executions/{execution_id}/retry",
    operation_id="retryExecution",
    status_code=status.HTTP_202_ACCEPTED,
)
def retry(execution_id: uuid.UUID, p: Approver, db: DbSession) -> ExecutionOut:
    new = automation.retry(db, p, execution_id)
    db.commit()
    dispatch.execute_automation(str(new.id))
    db.expire_all()
    req = _get_request(db, p, new.approval_request_id)
    fresh = db.get(WorkflowExecution, new.id)
    fresh = present(fresh, "fresh")
    return _Out(db, p, [req]).execution(fresh)
