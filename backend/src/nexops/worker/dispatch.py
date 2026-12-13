"""Enqueue background work after the request's transaction has committed."""

from __future__ import annotations

import structlog

log = structlog.get_logger(__name__)


def ingest_document(document_id: str) -> None:
    from nexops.worker import tasks

    try:
        tasks.ingest_document.delay(document_id)
    except Exception:  # broker down: the document stays "uploaded" and can be re-queued
        log.exception("enqueue_failed", task="ingest_document", document_id=document_id)


def classify_ticket(ticket_id: str) -> None:
    from nexops.ai_platform.gateway import get_gateway
    from nexops.core.config import get_settings

    if not get_gateway(get_settings()).configured:
        return  # no provider: nothing to suggest, and nothing is pretended
    from nexops.worker import tasks

    try:
        tasks.classify_ticket.delay(ticket_id)
    except Exception:  # a broker outage must not fail ticket creation
        log.exception("enqueue_failed", task="classify_ticket", ticket_id=ticket_id)
