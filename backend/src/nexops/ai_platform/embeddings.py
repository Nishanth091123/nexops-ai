"""Embedding model access (ADR 0005).

The model (bge-small-en-v1.5, 384 dimensions) runs locally through sentence-transformers, an
optional dependency (``uv sync --extra embeddings``). When it is switched off, not installed, or
its files cannot be downloaded, ``get_embedder()`` returns ``None`` and search runs keyword-only
and reports ``mode: keyword_only``. Results are never presented as semantic when
they are not.
"""

from __future__ import annotations

import threading
from typing import Protocol

import structlog

from nexops.core.config import Settings, get_settings
from nexops.modules.knowledge.infrastructure.models import EMBEDDING_DIM

log = structlog.get_logger(__name__)

# bge models expect this instruction in front of search queries (not in front of passages).
QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    name: str

    def embed_passages(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str) -> None:
        from sentence_transformers import SentenceTransformer  # optional dependency

        self.name = model_name
        self._model = SentenceTransformer(model_name, device="cpu")
        dim = self._model.get_sentence_embedding_dimension()
        if dim != EMBEDDING_DIM:
            raise ValueError(
                f"{model_name} has {dim} dimensions; the database expects {EMBEDDING_DIM}"
            )

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(texts, normalize_embeddings=True, batch_size=32)
        return [list(map(float, v)) for v in vectors]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_passages([QUERY_INSTRUCTION + text])[0]


_lock = threading.Lock()
_state: dict[str, object] = {}
_override: Embedder | None = None
_override_set = False


def set_embedder_override(embedder: Embedder | None) -> None:
    """Tests install a deterministic embedder here (or ``None`` for keyword-only)."""
    global _override, _override_set
    _override, _override_set = embedder, True


def clear_embedder_override() -> None:
    global _override, _override_set
    _override, _override_set = None, False


def embedder_status(settings: Settings | None = None) -> tuple[str, str]:
    """(status, detail) for Administration > Integrations, without loading the model."""
    settings = settings or get_settings()
    if _override_set:
        return ("configured", "Test embedder") if _override else ("disabled", "Off in tests")
    if not settings.embeddings_enabled:
        return (
            "not_configured",
            "Search runs keyword-only (Postgres full-text). For hybrid semantic search install the "
            "embeddings extra (uv sync --extra embeddings), set EMBEDDINGS_ENABLED=true and make "
            f"sure the server can download {settings.embedding_model} from Hugging Face.",
        )
    error = _state.get("error")
    if error:
        return (
            "error",
            f"Could not load {settings.embedding_model}: {error}. Search is keyword-only.",
        )
    if _state.get("model"):
        return "configured", f"{settings.embedding_model} loaded ({EMBEDDING_DIM} dimensions)."
    return "configured", f"{settings.embedding_model} enabled; it loads on first use."


def get_embedder(settings: Settings | None = None) -> Embedder | None:
    if _override_set:
        return _override
    settings = settings or get_settings()
    if not settings.embeddings_enabled:
        return None
    with _lock:
        if "model" in _state:
            return _state["model"]  # type: ignore[return-value]
        if "error" in _state:
            return None
        try:
            model: Embedder = SentenceTransformerEmbedder(settings.embedding_model)
        except Exception as exc:  # missing package, no network, wrong dimensions
            _state["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
            log.warning("embedder_unavailable", error=_state["error"])
            return None
        _state["model"] = model
        return model
