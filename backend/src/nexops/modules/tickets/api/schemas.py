"""Ticket request/response models (see openapi.yaml: TicketSummary, TicketDetail, ...)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from nexops.modules.tickets.domain.constants import Priority, Severity, TicketStatus

# "auto": routed from the ticket text by the trained classifier when it was created.
SetBy = Literal["ai", "auto", "human"] | None
SlaStateOut = Literal["ok", "at_risk", "breached", "met", "paused"]


class UserRef(BaseModel):
    id: uuid.UUID
    full_name: str


class CategoryRef(BaseModel):
    id: uuid.UUID
    name: str


class TicketCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=10000)
    category_id: uuid.UUID | None = None
    subcategory_id: uuid.UUID | None = None
    priority: Priority | None = None
    source: Literal["portal", "copilot"] = "portal"


class TicketUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, min_length=5, max_length=10000)
    status: TicketStatus | None = None
    priority: Priority | None = None
    severity: Severity | None = None
    category_id: uuid.UUID | None = None
    subcategory_id: uuid.UUID | None = None


class TicketSummary(BaseModel):
    id: uuid.UUID
    number: str
    title: str
    status: TicketStatus
    priority: Priority
    severity: Severity
    category: CategoryRef | None
    requester: UserRef
    assignee: UserRef | None
    assignment_group: CategoryRef | None
    created_at: datetime
    resolution_due_at: datetime | None
    sla_state: SlaStateOut
    sla_risk_score: float | None = None
    ai_confidence: float | None = None
    is_synthetic: bool


class CommentOut(BaseModel):
    id: uuid.UUID
    author: UserRef | None
    body: str
    is_internal: bool
    is_ai_generated: bool
    created_at: datetime
    # Who wrote it, for the conversation view: the requester, an IT engineer or a manager.
    author_role: Literal["requester", "engineer", "manager"] | None = None


class AttachmentOut(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime


class SlaFeatureOut(BaseModel):
    feature: str  # readable, e.g. "Priority = P1" or "Time used = 80%"
    contribution: float  # log-odds contribution; positive pushes towards a breach


class SlaRiskOut(BaseModel):
    """SLA-breach prediction from the trained model, with the features that drove it."""

    score: float
    label: Literal["at_risk", "ok"]
    top_features: list[SlaFeatureOut]
    model_version: str
    scored_at: datetime


class TicketDetail(TicketSummary):
    description: str
    source: str
    subcategory: CategoryRef | None
    urgency_score: float | None
    entities: dict[str, Any] | None
    category_set_by: SetBy
    priority_set_by: SetBy
    response_due_at: datetime | None
    first_response_at: datetime | None
    resolved_at: datetime | None
    resolution_notes: str | None
    escalation_level: int
    rating: int | None
    department: CategoryRef | None = None
    sla_risk: SlaRiskOut | None = None
    eta_at: datetime | None = None
    waiting_for_parts: bool = False
    # For the Email button (opens the user's own mail app; nothing is sent by the server).
    requester_email: str | None = None
    assignee_email: str | None = None
    comments: list[CommentOut]
    attachments: list[AttachmentOut]


class TicketPage(BaseModel):
    items: list[TicketSummary]
    next_cursor: str | None


class TicketQueues(BaseModel):
    """Counts of open tickets per agent queue."""

    mine: int
    my_groups: int
    unassigned: int
    at_risk: int
    breached: int
    open: int


class AssignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assignee_id: uuid.UUID | None = None
    assignment_group_id: uuid.UUID | None = None


class ReasonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=5, max_length=2000)


class ResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resolution_notes: str = Field(min_length=5, max_length=10000)
    used_suggestion_id: uuid.UUID | None = None


class RatingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    score: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=2000)


class CommentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=10000)
    is_internal: bool = False


class HistoryEntry(BaseModel):
    event: str
    actor_type: Literal["user", "ai", "system"]
    actor: UserRef | None
    field: str | None
    old_value: str | None
    new_value: str | None
    created_at: datetime


class RelatedTicket(BaseModel):
    ticket: TicketSummary
    relation: Literal["duplicate_of", "related_to", "caused_by", "similar"]
    similarity: float | None = None
    direction: Literal["outgoing", "incoming"] = "outgoing"


class LinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_ticket_id: uuid.UUID
    link_type: Literal["duplicate_of", "related_to", "caused_by"]


class SubcategoryOut(CategoryRef):
    is_active: bool = True
    default_group_id: uuid.UUID | None = None


class CategoryOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    is_active: bool
    default_group_id: uuid.UUID | None
    subcategories: list[SubcategoryOut]


class AssignmentGroupOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    members: list[UserRef]
