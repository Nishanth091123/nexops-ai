"""Conversational Copilot: retrieval-augmented answers with citations, streamed as SSE.

Answers come only from knowledge-base passages the user is allowed to read. Passages flagged by
the prompt-injection screen are never sent to the model. When nothing relevant is found the
Copilot says so instead of letting the model guess.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexops.ai_platform.gateway import get_gateway
from nexops.ai_platform.models import AiConversation, AiMessage
from nexops.ai_platform.prompts import ANSWER, SUMMARY, prompt_version_id, untrusted
from nexops.core.errors import AppError, NotFound
from nexops.db.session import get_sessionmaker
from nexops.modules.audit.application import service as audit
from nexops.modules.identity.application.principal import Principal
from nexops.modules.knowledge.infrastructure.models import KbArticle, KbChunk
from nexops.modules.tickets.api.schemas import TicketCreate
from nexops.modules.tickets.application import service as tickets
from nexops.services.knowledge_retrieval import service as kb
from nexops.services.ticket_intelligence.service import check_citations

log = structlog.get_logger(__name__)

NO_SOURCES_ANSWER = (
    "I could not find anything about this in the knowledge base, so I will not guess. "
    "You can raise a ticket from this conversation and an IT engineer will help."
)
HISTORY_MESSAGES = 6


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def get_conversation(db: Session, p: Principal, conversation_id: uuid.UUID) -> AiConversation:
    conv = db.get(AiConversation, conversation_id)
    if conv is None or conv.tenant_id != p.tenant_id or conv.user_id != p.id:
        raise NotFound("Conversation not found.")
    return conv


def list_conversations(db: Session, p: Principal) -> list[AiConversation]:
    return list(
        db.scalars(
            select(AiConversation)
            .where(AiConversation.tenant_id == p.tenant_id, AiConversation.user_id == p.id)
            .order_by(AiConversation.updated_at.desc())
            .limit(50)
        )
    )


def messages(db: Session, conv: AiConversation) -> list[AiMessage]:
    return list(
        db.scalars(
            select(AiMessage)
            .where(AiMessage.conversation_id == conv.id, AiMessage.role.in_(("user", "assistant")))
            .order_by(AiMessage.created_at, AiMessage.id)
        )
    )


def start(db: Session, p: Principal, ticket_id: uuid.UUID | None) -> AiConversation:
    if ticket_id is not None:
        tickets.visible_ticket(db, p, ticket_id)
    conv = AiConversation(tenant_id=p.tenant_id, user_id=p.id, ticket_id=ticket_id)
    db.add(conv)
    db.commit()
    return conv


def citations_for(db: Session, chunk_ids: list[uuid.UUID]) -> list[dict[str, Any]]:
    if not chunk_ids:
        return []
    rows = {
        r.id: r
        for r in db.execute(
            select(KbChunk.id, KbChunk.article_id, KbChunk.content, KbChunk.meta, KbArticle.title)
            .join(KbArticle, KbArticle.id == KbChunk.article_id)
            .where(KbChunk.id.in_(chunk_ids))
        )
    }
    return [
        {
            "chunk_id": str(cid),
            "article_id": str(rows[cid].article_id),
            "title": rows[cid].title,
            "page": (rows[cid].meta or {}).get("page"),
            "snippet": rows[cid].content[:280],
        }
        for cid in chunk_ids
        if cid in rows
    ]


def renumber_citations(text: str, cited: list[int]) -> str:
    """Rewrite [n] markers so they match the stored citation list (1..len(cited)).

    Markers pointing to sources that do not exist are left untouched so the reader can see them;
    they already make the answer ``not_verified``.
    """
    mapping = {n: i for i, n in enumerate(cited, start=1)}
    return re.sub(
        r"\[(\d+)\]",
        lambda m: f"[{mapping[int(m.group(1))]}]" if int(m.group(1)) in mapping else m.group(0),
        text,
    )


def answer_stream(p: Principal, conversation_id: uuid.UUID, question: str) -> Iterator[str]:
    """SSE generator. Uses its own session because it outlives the request handler."""
    with get_sessionmaker()() as db:
        conv = get_conversation(db, p, conversation_id)
        history = messages(db, conv)[-HISTORY_MESSAGES - 1 : -1]
        yield sse("step", {"label": "Searching the knowledge base"})
        mode, hits = kb.search(db, p, question, top_k=5)
        usable = [h for h in hits if not h.flagged]
        if len(usable) < len(hits):
            yield sse(
                "step", {"label": f"Skipped {len(hits) - len(usable)} passage(s) flagged as unsafe"}
            )
        if not usable:
            msg = _save(db, conv, NO_SOURCES_ANSWER, [], "not_applicable", None)
            yield sse("token", {"text": NO_SOURCES_ANSWER})
            yield from _proposal(db, p, question, msg)
            yield sse("done", {"message": message_dict(db, msg), "search_mode": mode})
            return
        yield sse("step", {"label": f"Found {len(usable)} relevant passage(s); writing the answer"})
        sources = "\n\n".join(
            f"[{i}] {untrusted(h.title)}{f' (page {h.page})' if h.page else ''}\n"
            f"<source>\n{untrusted(h.content)}\n</source>"
            for i, h in enumerate(usable, start=1)
        )
        transcript = "\n".join(f"{m.role}: {m.content[:1000]}" for m in history) or "(none)"
        pv = prompt_version_id(db, ANSWER)
        db.commit()
        parts: list[str] = []
        try:
            for delta in get_gateway().stream(
                ANSWER,
                {"sources": sources, "history": transcript, "question": question},
                tenant_id=p.tenant_id,
                user_id=p.id,
                service="copilot",
                prompt_version_id=pv,
            ):
                parts.append(delta)
                yield sse("token", {"text": delta})
        except AppError as exc:
            log.warning("copilot_stream_failed", code=exc.code)
            yield sse("error", {"code": exc.code, "message": exc.message})
            return
        text = "".join(parts).strip()
        cited, verification = check_citations(text, len(usable))
        chunk_ids = [usable[n - 1].chunk_id for n in cited]
        msg = _save(db, conv, renumber_citations(text, cited), chunk_ids, verification, pv)
        for c in citations_for(db, chunk_ids):
            yield sse("citation", c)
        yield from _proposal(db, p, question, msg)
        yield sse("done", {"message": message_dict(db, msg), "search_mode": mode})


def _proposal(db: Session, p: Principal, question: str, msg: AiMessage) -> Iterator[str]:
    """Emit an ``action_proposal`` event when a catalogue workflow fits (never runs it)."""
    from nexops.services.copilot.actions import ACTION_HINT, propose

    if not (p.can("automation.request") and ACTION_HINT.search(question)):
        return
    yield sse("step", {"label": "Checking whether an approved automation could help"})
    try:
        proposal = propose(db, p, question)
    except Exception:  # a proposal is optional; it must never break the answer
        log.exception("action_proposal_crashed")
        db.rollback()
        return
    if proposal:
        yield sse("action_proposal", {**proposal, "message_id": str(msg.id)})


def _save(
    db: Session,
    conv: AiConversation,
    content: str,
    chunk_ids: list[uuid.UUID],
    verification: str,
    pv: uuid.UUID | None,
) -> AiMessage:
    msg = AiMessage(
        tenant_id=conv.tenant_id,
        conversation_id=conv.id,
        role="assistant",
        content=content,
        cited_chunk_ids=chunk_ids,
        verification=verification,
        prompt_version_id=pv,
    )
    db.add(msg)
    conv.updated_at = datetime.now(UTC)
    db.commit()
    return msg


def add_user_message(db: Session, conv: AiConversation, content: str) -> AiMessage:
    msg = AiMessage(tenant_id=conv.tenant_id, conversation_id=conv.id, role="user", content=content)
    db.add(msg)
    if not conv.title:
        conv.title = content.strip().splitlines()[0][:80]
    db.commit()
    return msg


def message_dict(db: Session, m: AiMessage) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "role": m.role,
        "content": m.content,
        "verification": m.verification,
        "citations": citations_for(db, list(m.cited_chunk_ids or [])),
        "feedback": m.feedback,
        "created_at": m.created_at.isoformat(),
    }


def feedback(
    db: Session, p: Principal, message_id: uuid.UUID, value: int, reason: str | None
) -> None:
    msg = db.get(AiMessage, message_id)
    if msg is None or msg.tenant_id != p.tenant_id or msg.role != "assistant":
        raise NotFound("Message not found.")
    get_conversation(db, p, msg.conversation_id)
    msg.feedback, msg.feedback_reason = value, reason
    db.commit()


def create_ticket(db: Session, p: Principal, conversation_id: uuid.UUID) -> tuple[uuid.UUID, bool]:
    """Raise a ticket from the conversation.

    Returns (ticket id, whether the AI wrote the summary).
    """
    conv = get_conversation(db, p, conversation_id)
    if conv.escalated and conv.ticket_id:
        return conv.ticket_id, False
    msgs = messages(db, conv)
    user_lines = [m.content for m in msgs if m.role == "user"]
    if not user_lines:
        raise AppError(
            "Ask something first; there is nothing to turn into a ticket.",
            code="empty_conversation",
            status_code=422,
        )
    transcript = "\n".join(f"{m.role}: {m.content[:2000]}" for m in msgs)[-8000:]
    ai_written = False
    gateway = get_gateway()
    title = (conv.title or user_lines[0])[:200]
    description = "Raised from a Copilot conversation.\n\nWhat the user asked:\n" + "\n".join(
        f"- {line[:1500]}" for line in user_lines
    )
    if gateway.configured:
        try:
            pv = prompt_version_id(db, SUMMARY)
            db.commit()
            data, _ = gateway.generate(
                SUMMARY,
                {"transcript": transcript},
                tenant_id=p.tenant_id,
                user_id=p.id,
                service="copilot_summary",
                prompt_version_id=pv,
                json_output=True,
            )
            if str(data.get("title", "")).strip() and len(str(data.get("description", ""))) >= 5:
                title = str(data["title"]).strip()[:200]
                description = (
                    str(data["description"]).strip()[:9000]
                    + "\n\n(Summary written by AI from the Copilot conversation.)"
                )
                ai_written = True
        except AppError:
            log.warning("summary_failed_using_transcript", conversation_id=str(conv.id))
    if len(title) < 3:
        title = "Copilot request"
    t = tickets.create_ticket(
        db, p, TicketCreate(title=title, description=description[:10000], source="copilot")
    )
    conv.ticket_id, conv.escalated = t.id, True
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="copilot.ticket_created",
        entity_type="ticket",
        entity_id=t.id,
        after={"conversation_id": str(conv.id), "ai_summary": ai_written},
    )
    db.commit()
    return t.id, ai_written
