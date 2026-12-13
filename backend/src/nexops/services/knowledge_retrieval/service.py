"""Knowledge base: articles, document ingestion and access-filtered search (keyword or hybrid)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, BinaryIO

import structlog
from sqlalchemy import Text, and_, delete, func, literal, or_, select
from sqlalchemy.orm import Session

from nexops.ai_platform.embeddings import get_embedder
from nexops.core.config import Settings
from nexops.core.errors import AppError, NotFound, ValidationFailed
from nexops.core.pagination import decode_cursor, encode_cursor
from nexops.core.storage import LocalStorage
from nexops.modules.audit.application import service as audit
from nexops.modules.identity.application.principal import Principal
from nexops.modules.knowledge.infrastructure.models import (
    KbArticle,
    KbCategory,
    KbChunk,
    KbDocument,
    KbFeedback,
)
from nexops.services.knowledge_retrieval.ingestion import (
    Chunk,
    ParseError,
    Section,
    chunk_sections,
    markdown_sections,
    parse_document,
)

log = structlog.get_logger(__name__)

KB_TYPES: dict[str, tuple[str, tuple[str, ...]]] = {
    "pdf": ("application/pdf", (".pdf",)),
    "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        (".docx",),
    ),
    "text": ("text/plain", (".txt", ".md")),
}
_KIND_BY_TYPE = {v[0]: k for k, v in KB_TYPES.items()}
STAFF_PERMISSION = "ticket.read.all"
RRF_K = 60


@dataclass
class Hit:
    chunk_id: uuid.UUID
    article_id: uuid.UUID
    title: str
    page: int | None
    snippet: str
    score: float
    content: str
    flagged: bool


# ----------------------------------------------------------------- visibility


def _visible(p: Principal) -> Any:
    cond = and_(KbArticle.tenant_id == p.tenant_id, KbArticle.status == "published")
    if not p.can(STAFF_PERMISSION):
        cond = and_(cond, KbArticle.visibility == "all")
    return cond


def get_article(db: Session, p: Principal, article_id: uuid.UUID) -> KbArticle:
    article = db.get(KbArticle, article_id)
    if article is None or article.tenant_id != p.tenant_id or article.status == "archived":
        raise NotFound("Article not found.")
    if article.status == "draft" and not p.can("kb.write"):
        raise NotFound("Article not found.")
    if article.visibility == "it_staff" and not p.can(STAFF_PERMISSION):
        raise NotFound("Article not found.")
    return article


def list_articles(
    db: Session,
    p: Principal,
    *,
    q: str | None,
    category_id: uuid.UUID | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[KbArticle], str | None]:
    stmt = select(KbArticle).where(KbArticle.tenant_id == p.tenant_id)
    if p.can("kb.write"):
        stmt = stmt.where(KbArticle.status != "archived")
        if not p.can(STAFF_PERMISSION):
            stmt = stmt.where(KbArticle.visibility == "all")
    else:
        stmt = stmt.where(_visible(p))
    if category_id:
        stmt = stmt.where(KbArticle.category_id == category_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        matching = select(KbChunk.article_id).where(
            KbChunk.search_vector.op("@@")(func.websearch_to_tsquery("english", q.strip()))
        )
        stmt = stmt.where(or_(KbArticle.title.ilike(like, escape="\\"), KbArticle.id.in_(matching)))
    raw = decode_cursor(cursor, 2)
    if raw:
        try:
            at, rid = datetime.fromisoformat(raw[0]), uuid.UUID(raw[1])
        except (TypeError, ValueError) as exc:
            raise AppError("The page cursor is not valid.", code="invalid_cursor") from exc
        stmt = stmt.where(
            or_(KbArticle.updated_at < at, and_(KbArticle.updated_at == at, KbArticle.id < rid))
        )
    rows = list(
        db.scalars(stmt.order_by(KbArticle.updated_at.desc(), KbArticle.id.desc()).limit(limit + 1))
    )
    page = rows[:limit]
    next_cursor = (
        encode_cursor([page[-1].updated_at.isoformat(), str(page[-1].id)])
        if len(rows) > limit
        else None
    )
    return page, next_cursor


def ratings(db: Session, article_ids: list[uuid.UUID]) -> dict[uuid.UUID, float]:
    if not article_ids:
        return {}
    rows = db.execute(
        select(KbFeedback.article_id, func.avg(KbFeedback.rating))
        .where(KbFeedback.article_id.in_(article_ids))
        .group_by(KbFeedback.article_id)
    )
    return {aid: round(float(avg), 2) for aid, avg in rows}


def my_ratings(
    db: Session, user_id: uuid.UUID, article_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    if not article_ids:
        return {}
    rows = db.execute(
        select(KbFeedback.article_id, KbFeedback.rating).where(
            KbFeedback.user_id == user_id, KbFeedback.article_id.in_(article_ids)
        )
    )
    return {aid: int(r) for aid, r in rows}


def documents_for(db: Session, article_ids: list[uuid.UUID]) -> dict[uuid.UUID, KbDocument]:
    if not article_ids:
        return {}
    docs = db.scalars(select(KbDocument).where(KbDocument.article_id.in_(article_ids)))
    return {d.article_id: d for d in docs}


def list_categories(db: Session, tenant_id: uuid.UUID) -> list[KbCategory]:
    return list(
        db.scalars(
            select(KbCategory).where(KbCategory.tenant_id == tenant_id).order_by(KbCategory.name)
        )
    )


def _check_category(db: Session, tenant_id: uuid.UUID, category_id: uuid.UUID | None) -> None:
    if category_id is None:
        return
    cat = db.get(KbCategory, category_id)
    if cat is None or cat.tenant_id != tenant_id:
        raise ValidationFailed(
            "Unknown knowledge category.", details=[{"field": "category_id", "issue": "not found"}]
        )


# ----------------------------------------------------------------- indexing


def _store_chunks(
    db: Session,
    article: KbArticle,
    chunks: list[Chunk],
    document_id: uuid.UUID | None,
) -> tuple[int, str | None]:
    """Replace the article's chunks. Returns (flagged count, embedding model or None)."""
    db.execute(delete(KbChunk).where(KbChunk.article_id == article.id))
    embedder = get_embedder()
    vectors: list[list[float]] | None = None
    if embedder and chunks:
        try:
            vectors = embedder.embed_passages([c.content for c in chunks])
        except Exception:  # an embedding failure degrades search; it must not lose the article
            log.exception("embedding_failed", article_id=str(article.id))
            vectors = None
    for i, c in enumerate(chunks):
        db.add(
            KbChunk(
                tenant_id=article.tenant_id,
                article_id=article.id,
                document_id=document_id,
                chunk_index=c.index,
                content=c.content,
                token_count=c.token_estimate,
                meta=c.meta,
                embedding=vectors[i] if vectors else None,
                injection_flagged=c.flagged,
            )
        )
    db.flush()
    return sum(c.flagged for c in chunks), (embedder.name if embedder and vectors else None)


def index_article_body(db: Session, article: KbArticle) -> None:
    if not article.body:
        return
    sections = markdown_sections(article.body) or [Section(article.body)]
    _store_chunks(db, article, chunk_sections(sections), None)


def create_article(
    db: Session, p: Principal, body: dict[str, Any], *, synthetic: bool = False
) -> KbArticle:
    _check_category(db, p.tenant_id, body.get("category_id"))
    article = KbArticle(
        tenant_id=p.tenant_id,
        title=body["title"].strip(),
        body=body["body"],
        category_id=body.get("category_id"),
        status=body.get("status") or "published",
        visibility=body.get("visibility") or "all",
        author_id=p.id,
        is_synthetic=synthetic,
    )
    db.add(article)
    db.flush()
    index_article_body(db, article)
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="kb.article_created",
        entity_type="kb_article",
        entity_id=article.id,
        after={"title": article.title, "status": article.status, "visibility": article.visibility},
    )
    return article


def update_article(
    db: Session, p: Principal, article_id: uuid.UUID, body: dict[str, Any]
) -> KbArticle:
    article = get_article(db, p, article_id)
    before = {"title": article.title, "status": article.status, "visibility": article.visibility}
    _check_category(db, p.tenant_id, body.get("category_id"))
    if db.scalar(select(KbDocument.id).where(KbDocument.article_id == article.id)):
        # Document-backed articles keep the document text; only metadata can change.
        article.title = body["title"].strip()
    else:
        article.title, article.body = body["title"].strip(), body["body"]
    article.category_id = body.get("category_id")
    if body.get("status"):
        article.status = body["status"]
    if body.get("visibility"):
        article.visibility = body["visibility"]
    db.flush()
    if article.body and not db.scalar(
        select(KbDocument.id).where(KbDocument.article_id == article.id)
    ):
        index_article_body(db, article)
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="kb.article_updated",
        entity_type="kb_article",
        entity_id=article.id,
        before=before,
        after={"title": article.title, "status": article.status, "visibility": article.visibility},
    )
    return article


def archive_article(db: Session, p: Principal, article_id: uuid.UUID) -> None:
    article = get_article(db, p, article_id)
    article.status = "archived"
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="kb.article_archived",
        entity_type="kb_article",
        entity_id=article.id,
    )


def rate_article(
    db: Session, p: Principal, article_id: uuid.UUID, rating: int, comment: str | None
) -> None:
    article = get_article(db, p, article_id)
    row = db.scalar(
        select(KbFeedback).where(KbFeedback.article_id == article.id, KbFeedback.user_id == p.id)
    )
    if row is None:
        db.add(
            KbFeedback(
                tenant_id=p.tenant_id,
                article_id=article.id,
                user_id=p.id,
                rating=rating,
                comment=comment,
            )
        )
    else:
        row.rating, row.comment = rating, comment


def upload_document(
    db: Session,
    settings: Settings,
    p: Principal,
    stream: BinaryIO,
    filename: str | None,
    *,
    title: str | None,
    category_id: uuid.UUID | None,
    visibility: str,
) -> KbDocument:
    _check_category(db, p.tenant_id, category_id)
    stored = LocalStorage(settings).save(stream, filename, prefix="kb", allowed=KB_TYPES)
    article = KbArticle(
        tenant_id=p.tenant_id,
        title=(title or stored.filename.rsplit(".", 1)[0]).strip()[:200] or stored.filename,
        body=None,
        category_id=category_id,
        status="published",
        visibility=visibility,
        author_id=p.id,
    )
    db.add(article)
    db.flush()
    doc = KbDocument(
        tenant_id=p.tenant_id,
        article_id=article.id,
        original_filename=stored.filename,
        storage_key=stored.storage_key,
        content_type=stored.content_type,
        size_bytes=stored.size_bytes,
        sha256=stored.sha256,
        status="uploaded",
    )
    db.add(doc)
    db.flush()
    audit.record(
        db,
        tenant_id=p.tenant_id,
        actor_id=p.id,
        action="kb.document_uploaded",
        entity_type="kb_document",
        entity_id=doc.id,
        after={"filename": doc.original_filename, "size_bytes": doc.size_bytes},
    )
    return doc


def ingest_document(db: Session, settings: Settings, document_id: uuid.UUID) -> None:
    """Parse, chunk, screen and index one document. Idempotent: re-running replaces its chunks."""
    doc = db.get(KbDocument, document_id)
    if doc is None:
        return
    article = db.get(KbArticle, doc.article_id)
    if article is None:
        return
    doc.status, doc.error_message = "processing", None
    db.commit()
    try:
        data = LocalStorage(settings).path_for(doc.storage_key).read_bytes()
        sections = parse_document(data, _KIND_BY_TYPE.get(doc.content_type, "text"))
        chunks = chunk_sections(sections)
        flagged, model = _store_chunks(db, article, chunks, doc.id)
        doc.chunk_count, doc.flagged_chunk_count, doc.embedding_model = len(chunks), flagged, model
        doc.status = "ready"
    except (ParseError, OSError) as exc:
        db.rollback()
        doc = db.get(KbDocument, document_id)
        assert doc is not None
        doc.status, doc.error_message = "failed", str(exc)[:500]
    db.commit()


def get_document(db: Session, p: Principal, document_id: uuid.UUID) -> KbDocument:
    doc = db.get(KbDocument, document_id)
    if doc is None or doc.tenant_id != p.tenant_id:
        raise NotFound("Document not found.")
    return doc


# ----------------------------------------------------------------- search


def search(db: Session, p: Principal, query: str, top_k: int = 5) -> tuple[str, list[Hit]]:
    """Return (mode, hits). Hybrid = reciprocal-rank fusion of pgvector and full-text results."""
    query = query.strip()
    pool = max(top_k * 4, 20)
    tsq = func.replace(func.plainto_tsquery("english", query).cast(Text), "&", "|")
    or_query = func.to_tsquery("english", tsq)
    keyword_rank = func.ts_rank_cd(KbChunk.search_vector, or_query)
    base = select(KbChunk.id).join(KbArticle, KbArticle.id == KbChunk.article_id).where(_visible(p))
    keyword_ids = list(
        db.scalars(
            base.where(KbChunk.search_vector.op("@@")(or_query))
            .order_by(keyword_rank.desc(), KbChunk.id)
            .limit(pool)
        )
    )
    scores: dict[uuid.UUID, float] = {}
    for rank, cid in enumerate(keyword_ids):
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (RRF_K + rank + 1)

    mode = "keyword_only"
    embedder = get_embedder()
    if embedder is not None:
        try:
            vector = embedder.embed_query(query)
        except Exception:
            log.exception("query_embedding_failed")
            vector = None
        if vector is not None:
            mode = "hybrid"
            vector_ids = list(
                db.scalars(
                    base.where(KbChunk.embedding.is_not(None))
                    .order_by(KbChunk.embedding.cosine_distance(vector))
                    .limit(pool)
                )
            )
            for rank, cid in enumerate(vector_ids):
                scores[cid] = scores.get(cid, 0.0) + 1.0 / (RRF_K + rank + 1)

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:top_k]
    if not ranked:
        return mode, []
    headline = func.ts_headline(
        "english",
        KbChunk.content,
        or_query,
        literal('StartSel="", StopSel="", MaxWords=45, MinWords=20, MaxFragments=2'),
    )
    rows = {
        r.id: r
        for r in db.execute(
            select(
                KbChunk.id,
                KbChunk.article_id,
                KbChunk.content,
                KbChunk.meta,
                KbChunk.injection_flagged,
                KbArticle.title,
                headline.label("snippet"),
            )
            .join(KbArticle, KbArticle.id == KbChunk.article_id)
            .where(KbChunk.id.in_([cid for cid, _ in ranked]))
        )
    }
    hits = []
    for cid, score in ranked:
        r = rows[cid]
        snippet = r.snippet if r.snippet and r.snippet.strip() else r.content[:300]
        hits.append(
            Hit(
                chunk_id=cid,
                article_id=r.article_id,
                title=r.title,
                page=(r.meta or {}).get("page"),
                snippet=snippet.replace("\n", " ").strip(),
                score=round(score, 5),
                content=r.content,
                flagged=r.injection_flagged,
            )
        )
    return mode, hits
