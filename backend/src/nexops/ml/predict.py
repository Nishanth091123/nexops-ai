"""Serving: the text classifier for triage and SLA-breach scoring of open tickets."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

import numpy as np
import structlog
from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from nexops.ai_platform.models import IncidentPrediction
from nexops.core.invariants import present
from nexops.db import models as _all_models  # noqa: F401  (register every table)
from nexops.ml.features import SLA_CATEGORICAL, SlaSnapshot, classifier_text, readable
from nexops.ml.registry import CLASSIFIER_MODEL, SLA_MODEL, production
from nexops.modules.tickets.domain.constants import OPEN_STATUSES
from nexops.modules.tickets.infrastructure.models import Ticket, TicketCategory

log = structlog.get_logger(__name__)
SLA_KIND = "sla_breach"


# ------------------------------------------------------------------ classifier


def classify_text(db: Session, title: str, description: str) -> dict[str, Any] | None:
    """Return the classifier's prediction, or None when no production model is registered."""
    loaded = production(db, CLASSIFIER_MODEL)
    if loaded is None:
        return None
    text = [classifier_text(title, description)]
    out: dict[str, Any] = {"model": f"{CLASSIFIER_MODEL} v{loaded.version.version}"}
    for target in ("subcategory", "priority"):
        model = loaded.payload["models"][target]
        proba = model.predict_proba(text)[0]
        best = int(np.argmax(proba))
        out[target] = str(model.classes_[best])
        out[f"{target}_confidence"] = round(float(proba[best]), 3)
        if target == "subcategory":  # category probability = sum over its subcategories
            category_of = loaded.payload["category_of"]
            totals: dict[str, float] = {}
            for cls, pr in zip(model.classes_, proba, strict=True):
                key = category_of.get(str(cls))
                if key:
                    totals[key] = totals.get(key, 0.0) + float(pr)
            out["category_confidence"] = round(totals.get(category_of.get(out[target]), 0.0), 3)
    out["category"] = loaded.payload["category_of"].get(out["subcategory"])
    out["confidence"] = out["subcategory_confidence"]
    return out


# ------------------------------------------------------------------ SLA breach


def _contributions(model: Any, rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Per-row feature contributions (XGBoost SHAP values), grouped back to the input fields."""
    from xgboost import DMatrix

    vec, booster = model.named_steps["vec"], model.named_steps["xgb"].get_booster()
    matrix = vec.transform(rows)
    contribs = booster.predict(
        DMatrix(matrix, feature_names=list(vec.feature_names_)), pred_contribs=True
    )
    names = [n.split("=", 1)[0] for n in vec.feature_names_]
    out: list[list[dict[str, Any]]] = []
    for row, values in zip(rows, contribs, strict=True):
        grouped: dict[str, float] = defaultdict(float)
        for name, value in zip(names, values[:-1], strict=True):  # last column is the bias
            grouped[name] += float(value)
        top = sorted(grouped.items(), key=lambda kv: abs(kv[1]), reverse=True)[:4]
        out.append(
            [
                {"feature": readable(name, row[name]), "contribution": round(value, 3)}
                for name, value in top
                if abs(value) >= 0.01
            ]
        )
    return out


def score_open_tickets(
    db: Session, tenant_id: uuid.UUID | None = None, now: datetime | None = None
) -> int:
    """Score every open, non-paused ticket whose deadline is still ahead. Replaces old scores.

    Tickets already past their deadline are not predicted: they have breached, and the SLA
    state says so. The model was trained only on snapshots taken before the deadline.

    Returns the number of tickets scored (0 when no production model exists).
    """
    loaded = production(db, SLA_MODEL)
    if loaded is None:
        return 0
    now = now or datetime.now(UTC)
    query = select(Ticket).where(
        Ticket.status.in_([s.value for s in OPEN_STATUSES]),
        Ticket.resolution_due_at > now,
        Ticket.sla_paused_since.is_(None),
    )
    if tenant_id:
        query = query.where(Ticket.tenant_id == tenant_id)
    tickets = list(db.scalars(query))
    if not tickets:
        _drop_stale(db, now)
        return 0
    names = {c.id: c.name for c in db.scalars(select(TicketCategory))}
    load = dict(
        db.execute(
            select(Ticket.assignment_group_id, func.count())
            .where(Ticket.status.in_([s.value for s in OPEN_STATUSES]))
            .group_by(Ticket.assignment_group_id)
        ).all()
    )
    rows = []
    for t in tickets:
        due = present(t.resolution_due_at, "ticket.resolution_due_at")
        rows.append(
            SlaSnapshot(
                priority=t.priority,
                severity=t.severity,
                category=names.get(t.category_id, "Uncategorised")
                if t.category_id
                else "Uncategorised",
                subcategory=names.get(t.subcategory_id, "None") if t.subcategory_id else "None",
                group_open_load=max(int(load.get(t.assignment_group_id, 1)) - 1, 0),
                created_at=t.created_at,
                resolution_due_at=due,
                at=now,
                responded=t.first_response_at is not None,
                text_length=len(t.description),
            ).row()
        )
    model = loaded.payload["model"]
    scores = model.predict_proba(rows)[:, 1]
    explanations = _contributions(model, rows)
    threshold = float(loaded.payload.get("threshold", 0.5))
    db.execute(
        delete(IncidentPrediction).where(
            IncidentPrediction.kind == SLA_KIND,
            IncidentPrediction.ticket_id.in_([t.id for t in tickets]),
        )
    )
    db.execute(
        insert(IncidentPrediction),
        [
            {
                "id": uuid.uuid4(),
                "tenant_id": t.tenant_id,
                "ticket_id": t.id,
                "kind": SLA_KIND,
                "score": round(float(score), 4),
                "label": "at_risk" if score >= threshold else "ok",
                "model_version_id": loaded.version.id,
                "features_hash": hashlib.sha256(
                    json.dumps(row, sort_keys=True).encode()
                ).hexdigest(),
                "top_features": top,
                "created_at": now,
                "updated_at": now,
            }
            for t, score, row, top in zip(tickets, scores, rows, explanations, strict=True)
        ],
    )
    _drop_stale(db, now)
    log.info("sla_scored", tickets=len(tickets), model_version=loaded.version.version)
    return len(tickets)


def _drop_stale(db: Session, now: datetime) -> None:
    """Resolved, closed, paused or already-breached tickets keep no live risk score."""
    db.execute(
        delete(IncidentPrediction).where(
            IncidentPrediction.kind == SLA_KIND,
            IncidentPrediction.ticket_id.in_(
                select(Ticket.id).where(
                    Ticket.status.not_in([s.value for s in OPEN_STATUSES])
                    | Ticket.sla_paused_since.is_not(None)
                    | (Ticket.resolution_due_at <= now)
                )
            ),
        )
    )


def risk_scores(db: Session, ticket_ids: list[uuid.UUID]) -> dict[uuid.UUID, IncidentPrediction]:
    if not ticket_ids:
        return {}
    return {
        p.ticket_id: p
        for p in db.scalars(
            select(IncidentPrediction).where(
                IncidentPrediction.kind == SLA_KIND, IncidentPrediction.ticket_id.in_(ticket_ids)
            )
        )
    }


__all__ = ["SLA_CATEGORICAL", "SLA_KIND", "classify_text", "risk_scores", "score_open_tickets"]
