"""/copilot endpoints. Answers stream as Server-Sent Events (see the API contract)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from nexops.ai_platform.gateway import get_gateway
from nexops.ai_platform.models import AiConversation
from nexops.api.deps import AppSettings, DbSession, Principal, require
from nexops.core import rate_limit
from nexops.core.errors import AiNotConfigured
from nexops.modules.tickets.api.schemas import TicketDetail
from nexops.modules.tickets.application import serializers
from nexops.modules.tickets.application import service as tickets
from nexops.services.copilot import service as copilot
from nexops.worker import dispatch

router = APIRouter(prefix="/copilot", tags=["Copilot"])
User = Annotated[Principal, Depends(require("copilot.use"))]
Creator = Annotated[Principal, Depends(require("ticket.create"))]


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str | None
    ticket_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class CitationOut(BaseModel):
    chunk_id: uuid.UUID
    article_id: uuid.UUID
    title: str
    page: int | None
    snippet: str


class MessageOut(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    verification: Literal["verified", "not_verified", "not_applicable"]
    citations: list[CitationOut]
    feedback: int | None
    created_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class StartRequest(BaseModel):
    ticket_id: uuid.UUID | None = None


class SendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=4000)


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Literal[-1, 1]
    reason: str | None = Field(default=None, max_length=1000)


def conv_out(c: AiConversation) -> ConversationOut:
    return ConversationOut(
        id=c.id,
        title=c.title,
        ticket_id=c.ticket_id,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


@router.get("/conversations", operation_id="listConversations")
def list_conversations(p: User, db: DbSession) -> list[ConversationOut]:
    return [conv_out(c) for c in copilot.list_conversations(db, p)]


@router.post(
    "/conversations", operation_id="startConversation", status_code=status.HTTP_201_CREATED
)
def start(p: User, db: DbSession, body: StartRequest | None = None) -> ConversationOut:
    return conv_out(copilot.start(db, p, body.ticket_id if body else None))


@router.get("/conversations/{conversation_id}", operation_id="getConversation")
def get_conversation(conversation_id: uuid.UUID, p: User, db: DbSession) -> ConversationDetail:
    conv = copilot.get_conversation(db, p, conversation_id)
    msgs: list[dict[str, Any]] = [copilot.message_dict(db, m) for m in copilot.messages(db, conv)]
    return ConversationDetail(
        **conv_out(conv).model_dump(), messages=[MessageOut.model_validate(m) for m in msgs]
    )


@router.post("/conversations/{conversation_id}/messages", operation_id="sendMessage")
def send_message(
    conversation_id: uuid.UUID, body: SendRequest, p: User, db: DbSession, settings: AppSettings
) -> StreamingResponse:
    conv = copilot.get_conversation(db, p, conversation_id)
    rate_limit.hit(f"copilot:{p.id}", limit=settings.copilot_rate_per_minute, window_seconds=60)
    if not get_gateway(settings).configured:
        # Checked before anything is stored or streamed: a plain JSON 503 the UI can explain.
        raise AiNotConfigured(
            "The Copilot needs an AI provider. An administrator can set GEMINI_API_KEY; until "
            "then, use knowledge-base search."
        )
    copilot.add_user_message(db, conv, body.content.strip())
    return StreamingResponse(
        copilot.answer_stream(p, conv.id, body.content.strip()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/conversations/{conversation_id}/create-ticket",
    operation_id="createTicketFromConversation",
    status_code=status.HTTP_201_CREATED,
)
def create_ticket(conversation_id: uuid.UUID, p: Creator, db: DbSession) -> TicketDetail:
    if not p.can("copilot.use"):
        copilot.get_conversation(db, p, conversation_id)  # owner check still applies
    rate_limit.hit(f"ticket_create:{p.id}", limit=30, window_seconds=600)
    ticket_id, _ai = copilot.create_ticket(db, p, conversation_id)
    dispatch.classify_ticket(str(ticket_id))
    t = tickets.visible_ticket(db, p, ticket_id)
    return serializers.detail(db, t, include_internal=p.can("ticket.note.internal"))


@router.post(
    "/messages/{message_id}/feedback",
    operation_id="sendMessageFeedback",
    status_code=status.HTTP_204_NO_CONTENT,
)
def message_feedback(
    message_id: uuid.UUID, body: FeedbackRequest, p: User, db: DbSession
) -> Response:
    copilot.feedback(db, p, message_id, body.value, body.reason)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
