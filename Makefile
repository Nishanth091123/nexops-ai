.PHONY: help up down api web migrate seed test lint typecheck check seed-csv

help:  ## List targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

up:  ## Start Postgres + pgvector and Redis
	docker compose up -d postgres redis

down:  ## Stop the local stack
	docker compose down

migrate:  ## Apply database migrations
	cd backend && uv run alembic upgrade head

seed:  ## Reference data + synthetic demo users/tickets/KB articles (set SEED_DEMO_PASSWORD first)
	cd backend && uv run python -m nexops.seed --demo

api:  ## Run the API with reload on :8000
	cd backend && uv run uvicorn nexops.main:app --reload --port 8000

worker:  ## Run the Celery worker (document ingestion, AI triage)
	cd backend && uv run celery -A nexops.worker.celery_app worker --loglevel=INFO --concurrency=2

web:  ## Run the frontend dev server on :5173
	cd frontend && npm run dev

lint:  ## Ruff + oxlint
	cd backend && uv run ruff check . && uv run ruff format --check .
	cd frontend && npm run lint

typecheck:  ## mypy (strict) + tsc
	cd backend && uv run mypy
	cd frontend && npm run typecheck

test:  ## Backend and frontend tests (backend db tests need `make up`)
	cd backend && uv run pytest
	cd frontend && npm test

check: lint typecheck test  ## Everything CI runs, except Docker builds

seed-csv:  ## Write labelled synthetic tickets to var/synthetic_tickets.csv
	cd backend && uv run python -m nexops.synthetic.generator --out ../var/synthetic_tickets.csv
