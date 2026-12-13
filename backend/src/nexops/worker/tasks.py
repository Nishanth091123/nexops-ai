"""Background tasks. Each task opens its own database session and is safe to run twice."""

from __future__ import annotations

import uuid

import structlog

from nexops.core.config import get_settings
from nexops.db.session import get_sessionmaker
from nexops.worker.celery_app import celery_app

log = structlog.get_logger(__name__)


@celery_app.task(name="kb.ingest_document", autoretry_for=(ConnectionError,), max_retries=3)
def ingest_document(document_id: str) -> None:
    from nexops.services.knowledge_retrieval.service import ingest_document as run

    with get_sessionmaker()() as db:
        run(db, get_settings(), uuid.UUID(document_id))


@celery_app.task(name="ai.classify_ticket", max_retries=0)
def classify_ticket(ticket_id: str) -> None:
    """Create a pending AI classification suggestion for a new ticket (never auto-applied)."""
    from nexops.services.ticket_intelligence.service import suggest_for_new_ticket

    with get_sessionmaker()() as db:
        try:
            suggest_for_new_ticket(db, uuid.UUID(ticket_id))
        except Exception:  # AI being down must not affect the ticket itself
            log.exception("auto_classification_failed", ticket_id=ticket_id)


@celery_app.task(name="ml.score_sla", max_retries=0)
def score_sla() -> int:
    """Refresh SLA-breach risk scores for open tickets (no-op until a model is trained)."""
    from nexops.ml.predict import score_open_tickets

    with get_sessionmaker()() as db:
        scored = score_open_tickets(db)
        db.commit()
        return scored


@celery_app.task(name="automation.execute", max_retries=0)
def execute_automation(execution_id: str) -> None:
    """Run an approved workflow execution against the simulated IT environment."""
    from nexops.services.workflow_automation.service import run_execution

    with get_sessionmaker()() as db:
        run_execution(db, uuid.UUID(execution_id))


@celery_app.task(name="automation.expire_approvals", max_retries=0)
def expire_approvals() -> int:
    """Mark pending approval requests past their expiry time as expired."""
    from nexops.services.workflow_automation.service import expire_pending

    with get_sessionmaker()() as db:
        return expire_pending(db)
