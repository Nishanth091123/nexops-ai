"""Tables owned by the AI platform and the AI services.

- prompt_versions / llm_usage: LLM gateway (prompt registry and token/cost tracking)
- ai_conversations / ai_messages: Conversational Copilot
- ai_suggestions / ai_feedback / ticket_embeddings: Ticket Intelligence
- model_versions / incident_predictions: Predictive Analytics
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from nexops.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, check_in
from nexops.modules.knowledge.infrastructure.models import EMBEDDING_DIM

PROMPT_STATUSES = ("draft", "active", "retired")
LLM_OUTCOMES = ("ok", "error", "timeout", "fallback", "rate_limited", "invalid_output")
MESSAGE_ROLES = ("user", "assistant", "system", "tool")
VERIFICATION = ("verified", "not_verified", "not_applicable")
SUGGESTION_KINDS = ("classification", "solution", "summary", "duplicate")
SUGGESTION_STATUSES = ("pending", "applied", "accepted", "overridden", "rejected")
MODEL_STAGES = ("candidate", "production", "archived")


class PromptVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Versioned prompt templates. Global (not tenant-specific) in the 7-day scope."""

    __tablename__ = "prompt_versions"
    __table_args__ = (
        UniqueConstraint("name", "version"),
        CheckConstraint(check_in("status", PROMPT_STATUSES), name="status"),
    )

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    output_schema: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    model_hint: Mapped[str | None] = mapped_column(String(80))
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="draft")
    notes: Mapped[str | None] = mapped_column(Text)


class LlmUsage(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """One row per LLM or embedding call: provider, tokens, estimated cost, latency, outcome."""

    __tablename__ = "llm_usage"
    __table_args__ = (
        CheckConstraint(check_in("outcome", LLM_OUTCOMES), name="outcome"),
        Index("ix_llm_usage_tenant_created", "tenant_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    service: Mapped[str] = mapped_column(String(40), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    prompt_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("prompt_versions.id", ondelete="SET NULL")
    )
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(64))
    trace_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AiConversation(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "ai_conversations"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tickets.id", ondelete="SET NULL"), index=True
    )
    title: Mapped[str | None] = mapped_column(String(200))
    summary: Mapped[str | None] = mapped_column(Text)
    escalated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class AiMessage(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "ai_messages"
    __table_args__ = (
        CheckConstraint(check_in("role", MESSAGE_ROLES), name="role"),
        CheckConstraint(check_in("verification", VERIFICATION), name="verification"),
        CheckConstraint("feedback IS NULL OR feedback IN (-1, 1)", name="feedback"),
        Index("ix_ai_messages_conversation_created", "conversation_id", "created_at"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    cited_chunk_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, default=list
    )
    verification: Mapped[str] = mapped_column(String(16), nullable=False, default="not_applicable")
    prompt_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("prompt_versions.id", ondelete="SET NULL")
    )
    feedback: Mapped[int | None] = mapped_column(Integer)
    feedback_reason: Mapped[str | None] = mapped_column(Text)


class AiSuggestion(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """An AI output about a ticket, kept with its reasons so humans can review or override it."""

    __tablename__ = "ai_suggestions"
    __table_args__ = (
        CheckConstraint(check_in("kind", SUGGESTION_KINDS), name="kind"),
        CheckConstraint(check_in("status", SUGGESTION_STATUSES), name="status"),
        CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 1", name="confidence"),
    )

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    reasons: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    confidence: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # llm | ml | combined
    prompt_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("prompt_versions.id", ondelete="SET NULL")
    )
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("model_versions.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    decided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    override_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class TicketEmbedding(TenantMixin, TimestampMixin, Base):
    __tablename__ = "ticket_embeddings"
    __table_args__ = (
        Index(
            "ix_ticket_embeddings_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(120), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class ModelVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A trained ML model registered from MLflow, with its measured metrics."""

    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint("name", "version"),
        CheckConstraint(check_in("stage", MODEL_STAGES), name="stage"),
    )

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    stage: Mapped[str] = mapped_column(String(12), nullable=False, default="candidate")
    mlflow_run_id: Mapped[str | None] = mapped_column(String(64))
    artifact_uri: Mapped[str | None] = mapped_column(String(500))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    baseline_metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    training_data: Mapped[str] = mapped_column(String(200), nullable=False)
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class IncidentPrediction(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "incident_predictions"
    __table_args__ = (
        CheckConstraint("score BETWEEN 0 AND 1", name="score_range"),
        Index("ix_incident_predictions_ticket_kind", "ticket_id", "kind", "created_at"),
    )

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # e.g. sla_breach
    score: Mapped[float] = mapped_column(Float, nullable=False)
    label: Mapped[str | None] = mapped_column(String(40))
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False
    )
    features_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    top_features: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
