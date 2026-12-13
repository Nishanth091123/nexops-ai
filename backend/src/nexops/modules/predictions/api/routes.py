"""/predictions endpoints: SLA-breach risk list and the trained model registry."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select

from nexops.ai_platform.models import IncidentPrediction, ModelVersion
from nexops.api.deps import AppSettings, DbSession, Principal, require
from nexops.core import rate_limit
from nexops.ml.predict import SLA_KIND, score_open_tickets
from nexops.ml.registry import SLA_MODEL, production
from nexops.modules.tickets.api.schemas import SlaFeatureOut, TicketSummary
from nexops.modules.tickets.application import serializers
from nexops.modules.tickets.infrastructure.models import Ticket

router = APIRouter(prefix="/predictions", tags=["Predictions"])
Analyst = Annotated[Principal, Depends(require("analytics.view"))]
Configurer = Annotated[Principal, Depends(require("ai.configure"))]


class SlaRiskItem(BaseModel):
    ticket: TicketSummary
    score: float
    label: Literal["at_risk", "ok"]
    top_features: list[SlaFeatureOut]
    scored_at: datetime


class ModelVersionOut(BaseModel):
    name: str
    version: int
    stage: Literal["candidate", "production", "archived"]
    metrics: dict[str, Any]
    baseline_metrics: dict[str, Any]
    training_data: str
    trained_at: datetime
    tracked_in_mlflow: bool


class SlaRiskList(BaseModel):
    model_state: Literal["ready", "not_trained"]
    model: ModelVersionOut | None
    # Scores at or above this are labelled at_risk (chosen on the test split; see the report).
    threshold: float | None
    items: list[SlaRiskItem]


def model_out(m: ModelVersion) -> ModelVersionOut:
    return ModelVersionOut(
        name=m.name,
        version=m.version,
        stage=m.stage,
        metrics=m.metrics,
        baseline_metrics=m.baseline_metrics,
        training_data=m.training_data,
        trained_at=m.trained_at,
        tracked_in_mlflow=m.mlflow_run_id is not None,
    )


class RescoreResult(BaseModel):
    model_state: Literal["ready", "not_trained"]
    scored: int


@router.get("/sla-risk", operation_id="listSlaRisk")
def sla_risk(
    p: Analyst,
    db: DbSession,
    min_score: Annotated[float, Query(ge=0, le=1)] = 0.0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> SlaRiskList:
    """Open tickets ordered by predicted breach probability (highest first)."""
    loaded = production(db, SLA_MODEL)
    if loaded is None:
        return SlaRiskList(model_state="not_trained", model=None, threshold=None, items=[])
    rows = db.execute(
        select(IncidentPrediction, Ticket)
        .join(Ticket, Ticket.id == IncidentPrediction.ticket_id)
        .where(
            IncidentPrediction.kind == SLA_KIND,
            IncidentPrediction.tenant_id == p.tenant_id,
            IncidentPrediction.score >= min_score,
        )
        .order_by(IncidentPrediction.score.desc(), Ticket.number)
        .limit(limit)
    ).all()
    sums = serializers.summaries(db, [t for _, t in rows])
    return SlaRiskList(
        model_state="ready",
        model=model_out(loaded.version),
        threshold=float(loaded.payload.get("threshold", 0.5)),
        items=[
            SlaRiskItem(
                ticket=s,
                score=pred.score,
                label="at_risk" if pred.label == "at_risk" else "ok",
                top_features=[SlaFeatureOut(**f) for f in pred.top_features],
                scored_at=pred.created_at,
            )
            for s, (pred, _) in zip(sums, rows, strict=True)
        ],
    )


@router.post("/sla-risk/rescore", operation_id="rescoreSlaRisk")
def rescore(p: Configurer, db: DbSession, settings: AppSettings) -> RescoreResult:
    """Score open tickets now instead of waiting for the 5-minute schedule."""
    rate_limit.hit(f"sla_rescore:{p.tenant_id}", limit=6, window_seconds=60)
    if production(db, SLA_MODEL) is None:
        return RescoreResult(model_state="not_trained", scored=0)
    scored = score_open_tickets(db, p.tenant_id)
    db.commit()
    return RescoreResult(model_state="ready", scored=scored)


@router.get("/models", operation_id="listModels")
def models(p: Analyst, db: DbSession) -> list[ModelVersionOut]:
    """Every trained version with its test metrics next to the baseline it had to beat.

    Artifact paths and checksums are internal and not returned.
    """
    rows = db.scalars(select(ModelVersion).order_by(ModelVersion.name, ModelVersion.version.desc()))
    return [model_out(m) for m in rows]
