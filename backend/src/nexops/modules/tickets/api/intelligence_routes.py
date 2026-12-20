"""Ticket Intelligence endpoints: live classification preview, suggestions and decisions."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from nexops.ai_platform.gateway import get_gateway
from nexops.ai_platform.models import AiSuggestion, PromptVersion
from nexops.api.deps import AppSettings, CurrentPrincipal, DbSession, Principal, require
from nexops.core import rate_limit
from nexops.modules.tickets.api.schemas import RelatedTicket
from nexops.modules.tickets.application import serializers
from nexops.modules.tickets.application import service as tickets
from nexops.modules.tickets.domain.constants import Priority, Severity
from nexops.services.ticket_intelligence import service as ai

router = APIRouter(tags=["Ticket Intelligence"])
Creator = Annotated[Principal, Depends(require("ticket.create"))]
StaffReader = Annotated[Principal, Depends(require("ticket.read.all"))]
Updater = Annotated[Principal, Depends(require("ticket.update"))]
Overrider = Annotated[Principal, Depends(require("ai.override"))]


class ClassifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=10000)


class ClassificationFields(BaseModel):
    category_id: uuid.UUID | None = None
    subcategory_id: uuid.UUID | None = None
    priority: Priority | None = None
    severity: Severity | None = None
    assignment_group_id: uuid.UUID | None = None


class ClassificationSuggestion(BaseModel):
    fields: ClassificationFields
    urgency_score: float | None
    confidence: float
    reasons: list[str]
    sources: dict[str, Any]
    duplicates: list[RelatedTicket]


class CitationOut(BaseModel):
    chunk_id: uuid.UUID
    article_id: uuid.UUID
    title: str
    page: int | None = None
    snippet: str = ""


class SuggestionOut(BaseModel):
    id: uuid.UUID
    kind: Literal["classification", "solution", "summary", "duplicate"]
    status: Literal["pending", "applied", "accepted", "overridden", "rejected"]
    payload: dict[str, Any]
    reasons: list[str]
    confidence: float | None
    source: Literal["llm", "ml", "combined"]
    citations: list[CitationOut]
    verification: Literal["verified", "not_verified", "not_applicable"]
    prompt_version: str | None
    model_version: str | None
    created_at: datetime


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["accept", "override", "reject"]
    override: ClassificationFields | None = None
    reason: str | None = Field(default=None, max_length=1000)


def suggestion_out(db: DbSession, s: AiSuggestion) -> SuggestionOut:
    pv = db.get(PromptVersion, s.prompt_version_id) if s.prompt_version_id else None
    payload = s.payload or {}
    cited = set(payload.get("cited") or [])
    # Solutions keep a numbered list of sources; classifications keep {"llm": .., "ml": ..}.
    sources = payload.get("sources") if s.kind == "solution" else None
    citations = [
        CitationOut(
            chunk_id=src["chunk_id"],
            article_id=src["article_id"],
            title=src["title"],
            page=src.get("page"),
            snippet=src.get("snippet", ""),
        )
        for i, src in enumerate(sources if isinstance(sources, list) else [], start=1)
        if src.get("type") == "kb" and i in cited
    ]
    return SuggestionOut(
        id=s.id,
        kind=s.kind,
        status=s.status,
        payload=payload,
        reasons=list(s.reasons or []),
        confidence=s.confidence,
        source=s.source,
        citations=citations,
        verification=payload.get("verification", "not_applicable"),
        prompt_version=f"{pv.name}@v{pv.version}" if pv else None,
        model_version=payload.get("model"),
        created_at=s.created_at,
    )


class AiStatus(BaseModel):
    llm_configured: bool
    search_mode: Literal["hybrid", "keyword_only"]
    # A trained ticket classifier is in production: triage works without an LLM.
    ml_classifier: bool
    # A trained SLA-breach model is in production: tickets carry a risk score.
    sla_model: bool


@router.get("/ai/status", operation_id="getAiStatus")
def ai_status(p: CurrentPrincipal, db: DbSession, settings: AppSettings) -> AiStatus:
    """What the UI may offer. Names no provider, model or key: that is admin-only detail."""
    from nexops.ai_platform.embeddings import embedder_status
    from nexops.ml.registry import CLASSIFIER_MODEL, SLA_MODEL, production

    return AiStatus(
        llm_configured=get_gateway(settings).configured,
        search_mode="hybrid" if embedder_status(settings)[0] == "configured" else "keyword_only",
        ml_classifier=production(db, CLASSIFIER_MODEL) is not None,
        sla_model=production(db, SLA_MODEL) is not None,
    )


@router.post("/ai/tickets/classify", operation_id="previewClassification")
def preview(
    body: ClassifyRequest, p: Creator, db: DbSession, settings: AppSettings
) -> ClassificationSuggestion:
    rate_limit.hit(
        f"ai_classify:{p.id}", limit=settings.classify_rate_per_minute, window_seconds=60
    )
    result = ai.classify(db, p.tenant_id, p.id, body.title, body.description)
    # Employees only see their own tickets, so similar tickets are shown to IT staff only.
    duplicates = (
        [d for d in result.duplicates if tickets.can_see(db, p, d[0])]
        if p.can("ticket.read.all")
        else []
    )
    sums = serializers.summaries(db, [t for t, _ in duplicates])
    return ClassificationSuggestion(
        fields=ClassificationFields.model_validate(result.fields),
        urgency_score=result.urgency_score,
        confidence=result.confidence,
        reasons=result.reasons,
        sources=result.sources,
        duplicates=[
            RelatedTicket(ticket=s, relation="similar", similarity=score)
            for s, (_, score) in zip(sums, duplicates, strict=True)
        ],
    )


@router.get("/tickets/{ticket_id}/suggestions", operation_id="listTicketSuggestions")
def list_suggestions(ticket_id: uuid.UUID, p: StaffReader, db: DbSession) -> list[SuggestionOut]:
    return [suggestion_out(db, s) for s in ai.list_suggestions(db, p, ticket_id)]


@router.post(
    "/tickets/{ticket_id}/suggestions/classification",
    operation_id="generateClassification",
    status_code=status.HTTP_201_CREATED,
)
def generate_classification(
    ticket_id: uuid.UUID, p: Updater, db: DbSession, settings: AppSettings
) -> SuggestionOut:
    rate_limit.hit(
        f"ai_classify:{p.id}", limit=settings.classify_rate_per_minute, window_seconds=60
    )
    from nexops.modules.tickets.application import service as tickets

    t = tickets.visible_ticket(db, p, ticket_id)
    pending = db.scalar(
        select(AiSuggestion).where(
            AiSuggestion.ticket_id == t.id,
            AiSuggestion.kind == "classification",
            AiSuggestion.status == "pending",
        )
    )
    if pending:
        return suggestion_out(db, pending)
    s = ai.suggest_classification(db, t, p.id)
    db.commit()
    return suggestion_out(db, s)


@router.post(
    "/tickets/{ticket_id}/suggestions/solution",
    operation_id="generateSolution",
    status_code=status.HTTP_201_CREATED,
)
def generate_solution(
    ticket_id: uuid.UUID, p: Updater, db: DbSession, settings: AppSettings
) -> SuggestionOut:
    rate_limit.hit(
        f"ai_solution:{p.id}", limit=settings.classify_rate_per_minute, window_seconds=60
    )
    return suggestion_out(db, ai.suggest_solution(db, p, ticket_id))


@router.post("/suggestions/{suggestion_id}/decision", operation_id="decideSuggestion")
def decide(
    suggestion_id: uuid.UUID, body: DecisionRequest, p: Overrider, db: DbSession
) -> SuggestionOut:
    override = body.override.model_dump(mode="json", exclude_none=True) if body.override else None
    s = ai.decide(db, p, suggestion_id, body.decision, override, body.reason)
    return suggestion_out(db, s)
