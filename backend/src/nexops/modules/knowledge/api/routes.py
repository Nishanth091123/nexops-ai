"""/kb endpoints: articles, document uploads, categories, ratings and search."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field

from nexops.api.deps import AppSettings, DbSession, Principal, require
from nexops.core import rate_limit
from nexops.modules.knowledge.infrastructure.models import KbArticle, KbDocument
from nexops.modules.tickets.api.schemas import CategoryRef
from nexops.services.knowledge_retrieval import service as kb
from nexops.worker import dispatch

router = APIRouter(prefix="/kb", tags=["Knowledge"])
Reader = Annotated[Principal, Depends(require("kb.read"))]
Writer = Annotated[Principal, Depends(require("kb.write"))]


class DocumentOut(BaseModel):
    id: uuid.UUID
    article_id: uuid.UUID
    filename: str
    status: Literal["uploaded", "processing", "ready", "failed"]
    error_message: str | None
    chunk_count: int
    flagged_chunk_count: int
    embedding_model: str | None


class ArticleOut(BaseModel):
    id: uuid.UUID
    title: str
    body: str | None
    category: CategoryRef | None
    status: Literal["draft", "published", "archived"]
    visibility: Literal["all", "it_staff"]
    document: DocumentOut | None
    average_rating: float | None
    my_rating: int | None = None
    created_at: datetime
    updated_at: datetime
    is_synthetic: bool


class ArticlePage(BaseModel):
    items: list[ArticleOut]
    next_cursor: str | None


class ArticleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=10, max_length=100_000)
    category_id: uuid.UUID | None = None
    status: Literal["draft", "published"] | None = None
    visibility: Literal["all", "it_staff"] | None = None


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=500)
    top_k: int = Field(default=5, ge=1, le=20)


class SearchHitOut(BaseModel):
    chunk_id: uuid.UUID
    article_id: uuid.UUID
    title: str
    page: int | None
    snippet: str
    score: float


class SearchResponse(BaseModel):
    mode: Literal["hybrid", "keyword_only"]
    results: list[SearchHitOut]


class RatingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=2000)


def document_out(d: KbDocument) -> DocumentOut:
    return DocumentOut(
        id=d.id,
        article_id=d.article_id,
        filename=d.original_filename,
        status=d.status,
        error_message=d.error_message,
        chunk_count=d.chunk_count,
        flagged_chunk_count=d.flagged_chunk_count,
        embedding_model=d.embedding_model,
    )


def _articles_out(
    db: DbSession, p: Principal, rows: list[KbArticle], *, full: bool
) -> list[ArticleOut]:
    ids = [a.id for a in rows]
    avg = kb.ratings(db, ids)
    docs = kb.documents_for(db, ids)
    cats = {c.id: c.name for c in kb.list_categories(db, p.tenant_id)}
    mine = kb.my_ratings(db, p.id, ids) if full else {}
    return [
        ArticleOut(
            id=a.id,
            title=a.title,
            body=a.body if full else None,
            category=CategoryRef(id=a.category_id, name=cats[a.category_id])
            if a.category_id in cats
            else None,
            status=a.status,
            visibility=a.visibility,
            document=document_out(docs[a.id]) if a.id in docs else None,
            average_rating=avg.get(a.id),
            my_rating=mine.get(a.id),
            created_at=a.created_at,
            updated_at=a.updated_at,
            is_synthetic=a.is_synthetic,
        )
        for a in rows
    ]


@router.get("/articles", operation_id="listArticles")
def list_articles(
    p: Reader,
    db: DbSession,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    category_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> ArticlePage:
    rows, next_cursor = kb.list_articles(
        db, p, q=q, category_id=category_id, cursor=cursor, limit=limit
    )
    return ArticlePage(items=_articles_out(db, p, rows, full=False), next_cursor=next_cursor)


@router.post("/articles", operation_id="createArticle", status_code=status.HTTP_201_CREATED)
def create_article(body: ArticleInput, p: Writer, db: DbSession) -> ArticleOut:
    article = kb.create_article(db, p, body.model_dump())
    db.commit()
    return _articles_out(db, p, [article], full=True)[0]


@router.get("/articles/{article_id}", operation_id="getArticle")
def get_article(article_id: uuid.UUID, p: Reader, db: DbSession) -> ArticleOut:
    return _articles_out(db, p, [kb.get_article(db, p, article_id)], full=True)[0]


@router.patch("/articles/{article_id}", operation_id="updateArticle")
def update_article(
    article_id: uuid.UUID, body: ArticleInput, p: Writer, db: DbSession
) -> ArticleOut:
    article = kb.update_article(db, p, article_id, body.model_dump())
    db.commit()
    return _articles_out(db, p, [article], full=True)[0]


@router.delete(
    "/articles/{article_id}", operation_id="archiveArticle", status_code=status.HTTP_204_NO_CONTENT
)
def archive_article(article_id: uuid.UUID, p: Writer, db: DbSession) -> Response:
    kb.archive_article(db, p, article_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/articles/{article_id}/rating",
    operation_id="rateArticle",
    status_code=status.HTTP_204_NO_CONTENT,
)
def rate_article(article_id: uuid.UUID, body: RatingInput, p: Reader, db: DbSession) -> Response:
    kb.rate_article(db, p, article_id, body.rating, body.comment)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/documents", operation_id="uploadDocument", status_code=status.HTTP_202_ACCEPTED)
def upload_document(
    p: Writer,
    db: DbSession,
    settings: AppSettings,
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form(max_length=200)] = None,
    category_id: Annotated[uuid.UUID | None, Form()] = None,
    visibility: Annotated[Literal["all", "it_staff"], Form()] = "all",
) -> DocumentOut:
    rate_limit.hit(f"kb_upload:{p.id}", limit=20, window_seconds=600)
    doc = kb.upload_document(
        db,
        settings,
        p,
        file.file,
        file.filename,
        title=title,
        category_id=category_id,
        visibility=visibility,
    )
    db.commit()
    dispatch.ingest_document(str(doc.id))
    db.refresh(doc)
    return document_out(doc)


@router.get("/documents/{document_id}", operation_id="getDocumentStatus")
def get_document(document_id: uuid.UUID, p: Writer, db: DbSession) -> DocumentOut:
    return document_out(kb.get_document(db, p, document_id))


@router.post("/search", operation_id="searchKnowledge")
def search(body: SearchRequest, p: Reader, db: DbSession) -> SearchResponse:
    rate_limit.hit(f"kb_search:{p.id}", limit=60, window_seconds=60)
    mode, hits = kb.search(db, p, body.query, body.top_k)
    return SearchResponse(
        mode=mode,
        results=[
            SearchHitOut(
                chunk_id=h.chunk_id,
                article_id=h.article_id,
                title=h.title,
                page=h.page,
                snippet=h.snippet,
                score=h.score,
            )
            for h in hits
        ],
    )


class KbCategoryOut(BaseModel):
    id: uuid.UUID
    name: str


@router.get("/categories", operation_id="listKbCategories")
def list_categories(p: Reader, db: DbSession) -> list[KbCategoryOut]:
    return [KbCategoryOut(id=c.id, name=c.name) for c in kb.list_categories(db, p.tenant_id)]
