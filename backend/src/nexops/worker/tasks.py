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
