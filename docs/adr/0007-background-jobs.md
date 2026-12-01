# ADR 0007: Celery with Redis for background jobs

- Status: Accepted (2026-12-01, approved by the project owner as decision D7)

## Context
Ingestion, embeddings, training and automation must not block requests.

## Decision
Celery workers with Redis as broker; tasks are idempotent and record status in Postgres.

## Consequences
Mature, well known; Redis is also used for rate limiting and caching.

## Alternatives considered
RQ / Dramatiq (smaller ecosystems); FastAPI BackgroundTasks (not durable).
