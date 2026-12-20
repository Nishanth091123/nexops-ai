"""Ticket Intelligence: AI classification, duplicate hints and cited solution suggestions.

Every AI output is stored as an ``ai_suggestion`` with its reasons, confidence, prompt version
and model. Suggestions are never applied silently: an IT engineer accepts, overrides or rejects
them, and that decision is written to the ticket history and the audit log.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nexops.ai_platform.gateway import get_gateway
from nexops.ai_platform.models import AiSuggestion
from nexops.ai_platform.prompts import CLASSIFY, SOLUTION, prompt_version_id, untrusted
from nexops.core.errors import AiNotConfigured, AppError, Conflict, NotFound
from nexops.core.fulltext import any_word_query
from nexops.modules.audit.application import service as audit
from nexops.modules.identity.application.principal import Principal
from nexops.modules.tickets.api.schemas import TicketUpdate
from nexops.modules.tickets.application import service as tickets
from nexops.modules.tickets.infrastructure.models import Ticket, TicketCategory
from nexops.services.knowledge_retrieval import service as kb

PRIORITIES = ("P1", "P2", "P3", "P4")
SEVERITIES = ("critical", "high", "medium", "low")
OPEN = ("new", "triaged", "in_progress", "waiting_on_user", "escalated")
CITATION = re.compile(r"\[(\d{1,2})\]")


# ----------------------------------------------------------------- citations


def check_citations(text: str, source_count: int) -> tuple[list[int], str]:
    """Return (cited source numbers, verification).

    ``verified`` means grounded, not "true": the answer cites at least one retrieved source,
    every citation points to a real source, and every substantive line carries a citation.
    Anything else is ``not_verified``. The UI shows exactly this distinction.
    """
    cited = sorted({int(n) for n in CITATION.findall(text)})
    if not cited or any(n < 1 or n > source_count for n in cited):
        return [n for n in cited if 1 <= n <= source_count], "not_verified"
    lines = [ln.strip() for ln in text.splitlines() if len(ln.strip()) > 40]
    if any(not CITATION.search(ln) for ln in lines):
        return cited, "not_verified"
    return cited, "verified"


# ----------------------------------------------------------------- classification


def _category_rows(db: Session, tenant_id: uuid.UUID) -> list[TicketCategory]:
    return list(
        db.scalars(
            select(TicketCategory).where(
                TicketCategory.tenant_id == tenant_id, TicketCategory.is_active.is_(True)
            )
        )
    )


def _categories_prompt(rows: list[TicketCategory]) -> str:
    tops = sorted((c for c in rows if c.parent_id is None), key=lambda c: c.name)
    lines = []
    for top in tops:
        subs = sorted(c.name for c in rows if c.parent_id == top.id)
        lines.append(f"- {top.name}: {', '.join(subs) or '(none)'}")
    return "\n".join(lines)


def _clamp(value: Any, default: float | None = None) -> float | None:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return default


@dataclass
class Classification:
    fields: dict[str, Any]
    urgency_score: float | None
    confidence: float
    reasons: list[str]
    sources: dict[str, Any]
    duplicates: list[tuple[Ticket, float]]
    prompt_version_id: uuid.UUID | None
    model: str
    source: str = "llm"  # llm | ml | combined
    model_version_id: uuid.UUID | None = None


def triage_available(db: Session) -> bool:
    """Triage works with the LLM, the trained classifier, or both."""
    from nexops.ml.registry import CLASSIFIER_MODEL, production

    return get_gateway().configured or production(db, CLASSIFIER_MODEL) is not None


def _by_names(
    rows: list[TicketCategory], category: str | None, subcategory: str | None
) -> tuple[TicketCategory | None, TicketCategory | None]:
    by_name = {c.name.lower(): c for c in rows if c.parent_id is None}
    cat = by_name.get(str(category or "").strip().lower())
    sub = None
    if cat is not None and subcategory:
        sub = next(
            (
                c
                for c in rows
                if c.parent_id == cat.id and c.name.lower() == str(subcategory).strip().lower()
            ),
            None,
        )
    return cat, sub


def _fields(
    cat: TicketCategory | None, sub: TicketCategory | None, priority: Any, severity: Any
) -> dict[str, Any]:
    group = (sub.default_group_id if sub else None) or (cat.default_group_id if cat else None)
    return {
        "category_id": str(cat.id) if cat else None,
        "subcategory_id": str(sub.id) if sub else None,
        "priority": priority if priority in PRIORITIES else None,
        "severity": severity if severity in SEVERITIES else None,
        "assignment_group_id": str(group) if group else None,
    }


def classify(
    db: Session,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID | None,
    title: str,
    description: str,
    *,
    exclude_ticket: uuid.UUID | None = None,
) -> Classification:
    """Suggest triage fields from the LLM and/or the trained text classifier.

    Both run when available and their answers are kept side by side (``sources``) so a person
    can see when they disagree. Without either, ``AiNotConfigured`` is raised.
    """
    from nexops.ml.predict import classify_text
    from nexops.ml.registry import CLASSIFIER_MODEL, production

    rows = _category_rows(db, tenant_id)
    ml = classify_text(db, title, description)
    ml_version = production(db, CLASSIFIER_MODEL) if ml else None
    duplicates = similar_tickets(db, tenant_id, f"{title} {description}", exclude=exclude_ticket)
    if not get_gateway().configured:
        if ml is None:
            raise AiNotConfigured(
                "AI triage is not configured: set GEMINI_API_KEY (or a fallback LLM), or train "
                "the classifier with `python -m nexops.ml.train`."
            )
        cat, sub = _by_names(rows, ml["category"], ml["subcategory"])
        # A low-confidence priority is left empty rather than guessed.
        priority = ml["priority"] if ml["priority_confidence"] >= 0.5 else None
        reasons = [
            f"Text classifier (trained on synthetic tickets): {ml['category']} / "
            f"{ml['subcategory']} with {round(ml['subcategory_confidence'] * 100)}% probability.",
            f"Priority {ml['priority']} with {round(ml['priority_confidence'] * 100)}% probability"
            + ("." if priority else ", too uncertain to suggest."),
        ]
        return Classification(
            fields=_fields(cat, sub, priority, None),
            urgency_score=None,
            confidence=round(float(ml["confidence"]), 3),
            reasons=reasons,
            sources={"llm": None, "ml": ml},
            duplicates=duplicates,
            prompt_version_id=None,
            model=ml["model"],
            source="ml",
            model_version_id=ml_version.version.id if ml_version else None,
        )

    pv = prompt_version_id(db, CLASSIFY)
    db.commit()  # keep the prompt row even if the AI call fails
    data, result = get_gateway().generate(
        CLASSIFY,
        {"categories": _categories_prompt(rows), "title": title, "description": description},
        tenant_id=tenant_id,
        user_id=user_id,
        service="ticket_classify",
        prompt_version_id=pv,
        json_output=True,
    )
    reasons = [str(r)[:300] for r in (data.get("reasons") or []) if str(r).strip()][:6]
    category, subcategory = _by_names(rows, data.get("category"), data.get("subcategory"))
    if category is None and data.get("category"):
        reasons.append(
            f"The AI proposed an unknown category ({str(data['category'])[:60]}); left empty."
        )
    if ml and (ml["subcategory"] != (subcategory.name if subcategory else None)):
        reasons.append(
            f"The text classifier disagrees: it suggests {ml['category']} / {ml['subcategory']} "
            f"({round(ml['subcategory_confidence'] * 100)}%)."
        )
    confidence = _clamp(data.get("confidence"), 0.0) or 0.0
    model = f"{result.provider}:{result.model}"
    return Classification(
        fields=_fields(category, subcategory, data.get("priority"), data.get("severity")),
        urgency_score=_clamp(data.get("urgency_score")),
        confidence=round(confidence, 3),
        reasons=reasons or ["The AI gave no reasons; treat this suggestion with care."],
        sources={
            "llm": {
                "category": data.get("category"),
                "subcategory": data.get("subcategory"),
                "priority": data.get("priority"),
                "confidence": confidence,
                "model": model,
            },
            "ml": ml,
        },
        duplicates=duplicates,
        prompt_version_id=pv,
        model=model + (f" + {ml['model']}" if ml else ""),
        source="combined" if ml else "llm",
        model_version_id=ml_version.version.id if ml_version else None,
    )


def similar_tickets(
    db: Session,
    tenant_id: uuid.UUID,
    text: str,
    *,
    exclude: uuid.UUID | None = None,
    open_only: bool = True,
    limit: int = 3,
    min_rank: float = 0.05,
) -> list[tuple[Ticket, float]]:
    """Keyword similarity (Postgres full-text) against recent tickets.

    Shown as 'similar', never as 'duplicate': only a person can confirm a duplicate.
    """
    doc = func.to_tsvector("english", Ticket.title + " " + Ticket.description)
    # The old to_tsquery(replace(plainto_tsquery(...)::varchar(200))) cut long text mid-word and
    # crashed with a tsquery syntax error (found by the Day 6 ZAP scan).
    query = any_word_query(text[:2000])
    rank = func.ts_rank_cd(doc, query, 32)  # 32: rank / (rank + 1), range 0..1
    stmt = (
        select(Ticket, rank.label("rank"))
        .where(Ticket.tenant_id == tenant_id, doc.op("@@")(query))
        .where(Ticket.created_at >= datetime.now(UTC) - timedelta(days=30))
    )
    if open_only:
        stmt = stmt.where(Ticket.status.in_(OPEN))
    else:
        stmt = stmt.where(
            Ticket.status.in_(("resolved", "closed")), Ticket.resolution_notes.is_not(None)
        )
    if exclude:
        stmt = stmt.where(Ticket.id != exclude)
    rows = db.execute(stmt.order_by(rank.desc()).limit(limit)).all()
    return [(t, round(float(r), 3)) for t, r in rows if r >= min_rank]


def _store(
    db: Session,
    t: Ticket,
    *,
    kind: str,
    payload: dict[str, Any],
    reasons: list[str],
    confidence: float | None,
    pv: uuid.UUID | None,
    source: str = "llm",
    model_version_id: uuid.UUID | None = None,
) -> AiSuggestion:
    suggestion = AiSuggestion(
        tenant_id=t.tenant_id,
        ticket_id=t.id,
        kind=kind,
        payload=payload,
        reasons=reasons,
        confidence=confidence,
        source=source,
        prompt_version_id=pv,
        model_version_id=model_version_id,
        status="pending",
    )
    db.add(suggestion)
    db.flush()
    return suggestion


def suggest_classification(db: Session, t: Ticket, user_id: uuid.UUID | None) -> AiSuggestion:
    result = classify(db, t.tenant_id, user_id, t.title, t.description, exclude_ticket=t.id)
    payload = {
        "fields": result.fields,
        "urgency_score": result.urgency_score,
        "sources": result.sources,
        "similar_ticket_ids": [[str(d.id), score] for d, score in result.duplicates],
        "model": result.model,
    }
    if result.urgency_score is not None and t.urgency_score is None:
        t.urgency_score = result.urgency_score
    return _store(
        db,
        t,
        kind="classification",
        payload=payload,
        reasons=result.reasons,
        confidence=result.confidence,
        pv=result.prompt_version_id,
        source=result.source,
        model_version_id=result.model_version_id,
    )


def suggest_for_new_ticket(db: Session, ticket_id: uuid.UUID) -> None:
    t = db.get(Ticket, ticket_id)
    if t is None:
        return
    exists = db.scalar(
        select(AiSuggestion.id).where(
            AiSuggestion.ticket_id == t.id, AiSuggestion.kind == "classification"
        )
    )
    if exists:
        return  # idempotent: a retried task does not add a second suggestion
    suggest_classification(db, t, None)
    db.commit()


# ----------------------------------------------------------------- solution


def suggest_solution(db: Session, p: Principal, ticket_id: uuid.UUID) -> AiSuggestion:
    t = tickets.visible_ticket(db, p, ticket_id)
    query = f"{t.title}\n{t.description}"[:500]
    _mode, hits = kb.search(db, p, query, top_k=5)
    hits = [h for h in hits if not h.flagged]
    from nexops.modules.tickets.application.service import can_see

    resolved = [
        (other, score)
        for other, score in similar_tickets(
            db, t.tenant_id, query, exclude=t.id, open_only=False, limit=6, min_rank=0.1
        )
        if can_see(db, p, other)  # never draw on another department's tickets
    ][:3]
    if not hits and not resolved:
        raise AppError(
            "No knowledge-base article or resolved ticket matches this ticket, so no solution "
            "was generated. Consider writing a knowledge article once it is solved.",
            code="no_sources",
            status_code=422,
        )
    sources: list[dict[str, Any]] = []
    blocks: list[str] = []
    for h in hits:
        sources.append(
            {
                "type": "kb",
                "chunk_id": str(h.chunk_id),
                "article_id": str(h.article_id),
                "title": h.title,
                "page": h.page,
                "snippet": h.snippet,
            }
        )
        blocks.append(
            f"[{len(sources)}] Knowledge article: {untrusted(h.title)}\n"
            f"<source>\n{untrusted(h.content)}\n</source>"
        )
    for other, score in resolved:
        sources.append(
            {
                "type": "ticket",
                "ticket_id": str(other.id),
                "title": other.title,
                "similarity": score,
            }
        )
        blocks.append(
            f"[{len(sources)}] Resolved ticket: {untrusted(other.title)}\n"
            f"<source>\n{untrusted(other.description[:800])}\n"
            f"Resolution: {untrusted((other.resolution_notes or '')[:800])}\n</source>"
        )
    pv = prompt_version_id(db, SOLUTION)
    db.commit()
    text, result = get_gateway().generate(
        SOLUTION,
        {"sources": "\n\n".join(blocks), "title": t.title, "description": t.description},
        tenant_id=p.tenant_id,
        user_id=p.id,
        service="ticket_solution",
        prompt_version_id=pv,
    )
    text = str(text).strip()
    if "NO_RELEVANT_SOURCES" in text:
        raise AppError(
            "The AI found the matching sources not relevant to this ticket, so no solution "
            "was generated.",
            code="no_sources",
            status_code=422,
        )
    cited, verification = check_citations(text, len(sources))
    suggestion = _store(
        db,
        t,
        kind="solution",
        payload={
            "text": text,
            "sources": sources,
            "cited": cited,
            "verification": verification,
            "model": f"{result.provider}:{result.model}",
        },
        reasons=[f"Based on {len(hits)} knowledge passages and {len(resolved)} resolved tickets."],
        confidence=None,
        pv=pv,
    )
    db.commit()
    return suggestion


# ----------------------------------------------------------------- decisions


def list_suggestions(db: Session, p: Principal, ticket_id: uuid.UUID) -> list[AiSuggestion]:
    t = tickets.visible_ticket(db, p, ticket_id)
    return list(
        db.scalars(
            select(AiSuggestion)
            .where(AiSuggestion.ticket_id == t.id)
            .order_by(AiSuggestion.created_at.desc())
        )
    )


def decide(
    db: Session,
    p: Principal,
    suggestion_id: uuid.UUID,
    decision: str,
    override: dict[str, Any] | None,
    reason: str | None,
) -> AiSuggestion:
    s = db.get(AiSuggestion, suggestion_id)
    if s is None or s.tenant_id != p.tenant_id:
        raise NotFound("Suggestion not found.")
    t = tickets.visible_ticket(db, p, s.ticket_id)
    if s.status != "pending":
        raise Conflict("This suggestion was already decided.", code="already_decided")
    if decision == "override" and s.kind != "classification":
        raise Conflict(
            "Only classification suggestions can be overridden.", code="invalid_decision"
        )
    update: dict[str, Any] = {}
    if decision in ("accept", "override") and s.kind == "classification":
        values = dict(s.payload.get("fields") or {})
        if decision == "override":
            values.update({k: v for k, v in (override or {}).items() if v is not None})
        update = {
            k: values[k]
            for k in ("priority", "severity", "category_id", "subcategory_id")
            if values.get(k)
        }
    s.status = {"accept": "accepted", "override": "overridden", "reject": "rejected"}[decision]
    s.decided_by_id, s.decided_at = p.id, datetime.now(UTC)
    if decision == "override":
        s.override_payload = {"values": override, "reason": reason}
    elif reason:
        s.override_payload = {"reason": reason}
    tickets.record_history(db, t, p.id, f"ai_suggestion_{s.status}", s.kind, None, None)
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action=f"ai.suggestion_{s.status}",
        entity_type="ticket",
        entity_id=t.id,
        after={
            "suggestion_id": str(s.id),
            "kind": s.kind,
            "applied": update or None,
            "reason": reason,
        },
    )
    if update:
        # Commits the decision together with the field changes (one transaction).
        tickets.update_ticket(db, p, t.id, TicketUpdate(**update))
        if decision == "accept":
            # Human-approved AI values stay marked "ai" so reports can measure AI accuracy.
            if "category_id" in update:
                t.category_set_by = "ai"
            if "priority" in update:
                t.priority_set_by = "ai"
    db.commit()
    return s


def latest_confidence(db: Session, ticket_ids: list[uuid.UUID]) -> dict[uuid.UUID, float]:
    """Confidence of the newest classification suggestion per ticket (for list views)."""
    if not ticket_ids:
        return {}
    newest = (
        select(
            AiSuggestion.ticket_id,
            AiSuggestion.confidence,
            func.row_number()
            .over(partition_by=AiSuggestion.ticket_id, order_by=AiSuggestion.created_at.desc())
            .label("rn"),
        )
        .where(AiSuggestion.ticket_id.in_(ticket_ids), AiSuggestion.kind == "classification")
        .subquery()
    )
    rows = db.execute(select(newest.c.ticket_id, newest.c.confidence).where(newest.c.rn == 1))
    return {tid: float(c) for tid, c in rows if c is not None}
