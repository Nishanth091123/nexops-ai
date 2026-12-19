"""/admin/* endpoints for SLA policies, categories, assignment groups and integrations."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError

from nexops.ai_platform.models import LlmUsage, PromptVersion
from nexops.api.deps import AppSettings, DbSession, Principal, require
from nexops.core.errors import Conflict, NotFound, ValidationFailed
from nexops.core.invariants import present
from nexops.modules.admin.application import integrations
from nexops.modules.audit.application import service as audit
from nexops.modules.tickets.api.routes import category_tree, list_groups
from nexops.modules.tickets.api.schemas import AssignmentGroupOut, CategoryOut
from nexops.modules.tickets.application.service import users_with_permission
from nexops.modules.tickets.domain.constants import OPEN_STATUSES, Priority
from nexops.modules.tickets.infrastructure.models import (
    AssignmentGroup,
    SlaPolicy,
    Ticket,
    TicketCategory,
    assignment_group_members,
)

OPEN_STATUS_VALUES = tuple(s.value for s in OPEN_STATUSES)

router = APIRouter(prefix="/admin", tags=["Admin"])
SlaAdmin = Annotated[Principal, Depends(require("sla.configure"))]
CategoryAdmin = Annotated[Principal, Depends(require("category.manage"))]
SettingsAdmin = Annotated[Principal, Depends(require("settings.manage"))]


class SlaPolicyIO(BaseModel):
    priority: Priority
    response_minutes: int = Field(ge=1, le=60 * 24 * 90)
    resolution_minutes: int = Field(ge=1, le=60 * 24 * 365)

    @model_validator(mode="after")
    def _order(self) -> SlaPolicyIO:
        if self.response_minutes > self.resolution_minutes:
            raise ValueError("response_minutes must not exceed resolution_minutes")
        return self


class CategoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    parent_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=2000)
    default_group_id: uuid.UUID | None = None
    is_active: bool = True


class IntegrationStatus(BaseModel):
    key: str
    name: str
    status: Literal["configured", "not_configured", "error", "disabled"]
    detail: str | None
    last_checked_at: datetime | None


@router.get("/sla-policies", operation_id="listSlaPolicies")
def list_sla(p: SlaAdmin, db: DbSession) -> list[SlaPolicyIO]:
    rows = db.scalars(
        select(SlaPolicy).where(SlaPolicy.tenant_id == p.tenant_id).order_by(SlaPolicy.priority)
    )
    return [
        SlaPolicyIO(
            priority=r.priority,
            response_minutes=r.response_minutes,
            resolution_minutes=r.resolution_minutes,
        )
        for r in rows
    ]


@router.put("/sla-policies", operation_id="replaceSlaPolicies")
def replace_sla(body: list[SlaPolicyIO], p: SlaAdmin, db: DbSession) -> list[SlaPolicyIO]:
    if sorted(x.priority.value for x in body) != ["P1", "P2", "P3", "P4"]:
        raise ValidationFailed("Give exactly one policy for each of P1, P2, P3 and P4.")
    existing = {
        r.priority: r
        for r in db.scalars(select(SlaPolicy).where(SlaPolicy.tenant_id == p.tenant_id))
    }
    before = {k: [v.response_minutes, v.resolution_minutes] for k, v in existing.items()}
    for item in body:
        row = existing.get(item.priority.value)
        if row is None:
            db.add(
                SlaPolicy(
                    tenant_id=p.tenant_id,
                    priority=item.priority.value,
                    response_minutes=item.response_minutes,
                    resolution_minutes=item.resolution_minutes,
                )
            )
        else:
            row.response_minutes, row.resolution_minutes = (
                item.response_minutes,
                item.resolution_minutes,
            )
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="sla.policies_updated",
        entity_type="sla_policy",
        before=before,
        after={x.priority.value: [x.response_minutes, x.resolution_minutes] for x in body},
    )
    db.commit()
    return list_sla(p, db)


def _validate_category(
    db: DbSession, p: Principal, body: CategoryInput, own_id: uuid.UUID | None = None
) -> None:
    if body.parent_id is not None:
        parent = db.get(TicketCategory, body.parent_id)
        if (
            parent is None
            or parent.tenant_id != p.tenant_id
            or parent.parent_id is not None
            or parent.id == own_id
        ):
            raise ValidationFailed(
                "The parent must be an existing top-level category.",
                details=[{"field": "parent_id", "issue": "invalid parent"}],
            )
    if body.default_group_id is not None:
        group = db.get(AssignmentGroup, body.default_group_id)
        if group is None or group.tenant_id != p.tenant_id:
            raise ValidationFailed(
                "Unknown assignment group.",
                details=[{"field": "default_group_id", "issue": "not found"}],
            )


def _category_out(db: DbSession, p: Principal, category_id: uuid.UUID) -> CategoryOut:
    tree = category_tree(db, p.tenant_id, include_inactive=True)
    for c in tree:
        if c.id == category_id:
            return c
        for sub in c.subcategories:
            if sub.id == category_id:
                row = db.get(TicketCategory, category_id)
                row = present(row, "row")
                return CategoryOut(
                    id=row.id,
                    name=row.name,
                    description=row.description,
                    is_active=row.is_active,
                    default_group_id=row.default_group_id,
                    subcategories=[],
                )
    raise NotFound("Category not found.")


@router.post("/categories", operation_id="createCategory", status_code=status.HTTP_201_CREATED)
def create_category(body: CategoryInput, p: CategoryAdmin, db: DbSession) -> CategoryOut:
    _validate_category(db, p, body)
    cat = TicketCategory(
        tenant_id=p.tenant_id,
        name=body.name.strip(),
        parent_id=body.parent_id,
        description=body.description,
        default_group_id=body.default_group_id,
        is_active=body.is_active,
    )
    db.add(cat)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict(
            "A category with this name already exists here.", code="category_exists"
        ) from exc
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="category.created",
        entity_type="ticket_category",
        entity_id=cat.id,
        after=body.model_dump(mode="json"),
    )
    db.commit()
    return _category_out(db, p, cat.id)


@router.patch("/categories/{category_id}", operation_id="updateCategory")
def update_category(
    category_id: uuid.UUID, body: CategoryInput, p: CategoryAdmin, db: DbSession
) -> CategoryOut:
    cat = db.get(TicketCategory, category_id)
    if cat is None or cat.tenant_id != p.tenant_id:
        raise NotFound("Category not found.")
    _validate_category(db, p, body, own_id=cat.id)
    if body.parent_id is not None and db.scalar(
        select(TicketCategory.id).where(TicketCategory.parent_id == cat.id).limit(1)
    ):
        raise Conflict(
            "A category with subcategories cannot become a subcategory.", code="has_children"
        )
    before = {
        "name": cat.name,
        "parent_id": str(cat.parent_id) if cat.parent_id else None,
        "is_active": cat.is_active,
        "default_group_id": str(cat.default_group_id) if cat.default_group_id else None,
    }
    fields = body.model_fields_set
    cat.name = body.name.strip()
    if "parent_id" in fields:
        cat.parent_id = body.parent_id
    if "description" in fields:
        cat.description = body.description
    if "default_group_id" in fields:
        cat.default_group_id = body.default_group_id
    if "is_active" in fields:
        cat.is_active = body.is_active
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict(
            "A category with this name already exists here.", code="category_exists"
        ) from exc
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="category.updated",
        entity_type="ticket_category",
        entity_id=cat.id,
        before=before,
        after=body.model_dump(mode="json"),
    )
    db.commit()
    return _category_out(db, p, cat.id)


@router.get("/integrations", operation_id="listIntegrations")
def list_integrations(p: SettingsAdmin, settings: AppSettings) -> list[IntegrationStatus]:
    return [IntegrationStatus.model_validate(r) for r in integrations.list_status(settings)]


@router.post("/integrations/{key}/test", operation_id="testIntegration")
def test_integration(
    key: str, p: SettingsAdmin, db: DbSession, settings: AppSettings
) -> IntegrationStatus:
    if key not in integrations.DEFINITIONS:
        raise NotFound("Unknown integration.")
    result = IntegrationStatus.model_validate(integrations.test(key, settings))
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="integration.tested",
        entity_type="integration",
        entity_id=key,
        after={"status": result.status},
    )
    db.commit()
    return result


AiAdmin = Annotated[Principal, Depends(require("ai.configure"))]
RANGE_DAYS = {"7d": 7, "30d": 30, "90d": 90}


class AiUsageRow(BaseModel):
    service: str
    provider: str
    model: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    p95_latency_ms: int
    error_rate: float


class PromptOut(BaseModel):
    name: str
    version: int
    status: Literal["draft", "active", "retired"]
    model_hint: str | None
    created_at: datetime


@router.get("/ai-usage", operation_id="getAiUsage")
def ai_usage(
    p: AiAdmin, db: DbSession, range: Literal["7d", "30d", "90d"] = "30d"
) -> list[AiUsageRow]:
    since = datetime.now(UTC) - timedelta(days=RANGE_DAYS[range])
    rows = db.execute(
        select(
            LlmUsage.service,
            LlmUsage.provider,
            LlmUsage.model,
            func.count(),
            func.coalesce(func.sum(LlmUsage.input_tokens), 0),
            func.coalesce(func.sum(LlmUsage.output_tokens), 0),
            func.coalesce(func.sum(LlmUsage.cost_usd), 0),
            func.percentile_cont(0.95).within_group(LlmUsage.latency_ms),
            func.avg(case((LlmUsage.outcome.in_(("ok", "fallback")), 0.0), else_=1.0)),
        )
        .where(LlmUsage.tenant_id == p.tenant_id, LlmUsage.created_at >= since)
        .group_by(LlmUsage.service, LlmUsage.provider, LlmUsage.model)
        .order_by(LlmUsage.service)
    )
    return [
        AiUsageRow(
            service=r[0],
            provider=r[1],
            model=r[2],
            calls=int(r[3]),
            input_tokens=int(r[4]),
            output_tokens=int(r[5]),
            cost_usd=float(r[6]),
            p95_latency_ms=int(r[7] or 0),
            error_rate=round(float(r[8] or 0), 4),
        )
        for r in rows
    ]


@router.get("/prompts", operation_id="listPrompts")
def list_prompts(p: AiAdmin, db: DbSession) -> list[PromptOut]:
    from nexops.ai_platform.prompts import ALL_PROMPTS, prompt_version_id

    for prompt in ALL_PROMPTS:  # make sure every prompt in code is registered
        prompt_version_id(db, prompt)
    db.commit()
    rows = db.scalars(select(PromptVersion).order_by(PromptVersion.name, PromptVersion.version))
    return [
        PromptOut(
            name=r.name,
            version=r.version,
            status=r.status,
            model_hint=r.model_hint,
            created_at=r.created_at,
        )
        for r in rows
    ]


# ------------------------------------------------------------------ assignment groups
# Groups are routing configuration, like categories (a category's default_group_id points at
# one), so they share the category.manage permission.


class AssignmentGroupInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    member_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)


class AssignmentGroupPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    member_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)


def _group_out(db: DbSession, p: Principal, group_id: uuid.UUID) -> AssignmentGroupOut:
    for g in list_groups(p, db):
        if g.id == group_id:
            return g
    raise NotFound("Assignment group not found.")


def _own_group(db: DbSession, p: Principal, group_id: uuid.UUID) -> AssignmentGroup:
    group = db.get(AssignmentGroup, group_id)
    if group is None or group.tenant_id != p.tenant_id:
        raise NotFound("Assignment group not found.")
    return group


def _member_ids(db: DbSession, group_id: uuid.UUID) -> list[str]:
    rows = db.scalars(
        select(assignment_group_members.c.user_id).where(
            assignment_group_members.c.group_id == group_id
        )
    )
    return sorted(str(u) for u in rows)


def _set_members(db: DbSession, p: Principal, group_id: uuid.UUID, ids: list[uuid.UUID]) -> None:
    wanted = set(ids)
    staff = set(users_with_permission(db, p.tenant_id, "ticket.update"))
    if not wanted <= staff:
        raise ValidationFailed(
            "Members must be active IT staff (users who can work on tickets).",
            details=[
                {"field": "member_ids", "issue": f"not IT staff: {u}"}
                for u in sorted(str(x) for x in wanted - staff)
            ],
        )
    db.execute(
        assignment_group_members.delete().where(assignment_group_members.c.group_id == group_id)
    )
    if wanted:
        db.execute(
            assignment_group_members.insert(),
            [{"group_id": group_id, "user_id": u} for u in wanted],
        )


@router.post(
    "/assignment-groups",
    operation_id="createAssignmentGroup",
    status_code=status.HTTP_201_CREATED,
)
def create_group(body: AssignmentGroupInput, p: CategoryAdmin, db: DbSession) -> AssignmentGroupOut:
    group = AssignmentGroup(
        tenant_id=p.tenant_id, name=body.name.strip(), description=body.description
    )
    db.add(group)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("A group with this name already exists.", code="group_exists") from exc
    _set_members(db, p, group.id, body.member_ids)
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="assignment_group.created",
        entity_type="assignment_group",
        entity_id=group.id,
        after={"name": group.name, "members": _member_ids(db, group.id)},
    )
    db.commit()
    return _group_out(db, p, group.id)


@router.patch("/assignment-groups/{group_id}", operation_id="updateAssignmentGroup")
def update_group(
    group_id: uuid.UUID, body: AssignmentGroupPatch, p: CategoryAdmin, db: DbSession
) -> AssignmentGroupOut:
    group = _own_group(db, p, group_id)
    fields = body.model_fields_set
    if not fields:
        raise ValidationFailed("Give a name, a description or member_ids to change.")
    before = {"name": group.name, "members": _member_ids(db, group.id)}
    if "name" in fields:
        if body.name is None:
            raise ValidationFailed(
                "The name cannot be empty.", details=[{"field": "name", "issue": "required"}]
            )
        group.name = body.name.strip()
    if "description" in fields:
        group.description = body.description
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("A group with this name already exists.", code="group_exists") from exc
    if "member_ids" in fields and body.member_ids is not None:
        _set_members(db, p, group.id, body.member_ids)
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="assignment_group.updated",
        entity_type="assignment_group",
        entity_id=group.id,
        before=before,
        after={"name": group.name, "members": _member_ids(db, group.id)},
    )
    db.commit()
    return _group_out(db, p, group.id)


@router.delete(
    "/assignment-groups/{group_id}",
    operation_id="deleteAssignmentGroup",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_group(group_id: uuid.UUID, p: CategoryAdmin, db: DbSession) -> Response:
    group = _own_group(db, p, group_id)
    open_count = db.scalar(
        select(func.count())
        .select_from(Ticket)
        .where(Ticket.assignment_group_id == group.id, Ticket.status.in_(OPEN_STATUS_VALUES))
    )
    if open_count:
        raise Conflict(
            f"{open_count} open ticket(s) are still assigned to this group. "
            "Move them to another group first.",
            code="group_in_use",
        )
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="assignment_group.deleted",
        entity_type="assignment_group",
        entity_id=group.id,
        before={"name": group.name, "members": _member_ids(db, group.id)},
    )
    db.delete(group)  # closed tickets and category defaults keep working (FK is SET NULL)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
