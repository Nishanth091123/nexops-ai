.PHONY: help up down api web worker beat train migrate seed test lint typecheck check seed-csv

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

worker:  ## Run the Celery worker (ingestion, AI triage, SLA scoring, automation)
	cd backend && uv run celery -A nexops.worker.celery_app worker --loglevel=INFO --concurrency=2

beat:  ## Run the Celery beat scheduler (SLA risk every 5 min, approval expiry every 10 min)
	cd backend && uv run celery -A nexops.worker.celery_app beat --loglevel=INFO --schedule=var/celerybeat-schedule

train:  ## Train the classifier + SLA model on the synthetic tickets; writes ml/evaluation/report.md
	cd backend && uv run --extra ml python -m nexops.ml.train --report ../ml/evaluation/report.md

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

e2e:  ## Playwright end-to-end suite on a fresh seeded e2e database (set DEMO_PASSWORD; needs `make up`)
	cd e2e && npm ci && npx playwright test

security:  ## Bandit, pip-audit, npm audit (gitleaks and OWASP ZAP run in CI; see docs/security)
	uvx bandit==1.9.4 -q -r backend/src
	cd backend && mkdir -p var && uv export --frozen --no-hashes --all-extras --no-emit-project > var/requirements-audit.txt
	uvx pip-audit==2.10.1 -r backend/var/requirements-audit.txt --no-deps --disable-pip
	cd frontend && npm audit --audit-level=low
	cd e2e && npm audit --audit-level=low

check: lint typecheck test  ## Everything CI runs, except Docker builds, e2e and security scans

seed-csv:  ## Write labelled synthetic tickets to var/synthetic_tickets.csv
	cd backend && uv run python -m nexops.synthetic.generator --out ../var/synthetic_tickets.csv
