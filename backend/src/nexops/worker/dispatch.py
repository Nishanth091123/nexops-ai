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
    from nexops.db.session import get_sessionmaker
    from nexops.services.ticket_intelligence.service import triage_available

    with get_sessionmaker()() as db:
        if not triage_available(db):
            return  # no LLM and no trained classifier: nothing to suggest, nothing pretended
    from nexops.worker import tasks

    try:
        tasks.classify_ticket.delay(ticket_id)
    except Exception:  # a broker outage must not fail ticket creation
        log.exception("enqueue_failed", task="classify_ticket", ticket_id=ticket_id)


def score_sla() -> None:
    """Re-score open tickets for SLA-breach risk (also runs every few minutes on the beat)."""
    from nexops.worker import tasks

    try:
        tasks.score_sla.delay()
    except Exception:
        log.exception("enqueue_failed", task="score_sla")


def execute_automation(execution_id: str) -> None:
    from nexops.worker import tasks

    try:
        tasks.execute_automation.delay(execution_id)
    except Exception:  # the execution stays "queued"; an approver can retry it
        log.exception("enqueue_failed", task="execute_automation", execution_id=execution_id)
