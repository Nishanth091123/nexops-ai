# NexOps AI

An AI-assisted IT Service Management platform: ticketing with SLAs, AI triage, a
knowledge-base Copilot with citations, SLA-breach prediction, and approval-gated automation.

> **Status: in development (Day 1 of 7).** This repository currently contains the database
> schema and migrations, the API contract, the design system, the synthetic data generator, a
> health-check API, a design-system preview page, Docker images, and CI. Product features are
> added day by day; this README lists only what exists. See [What works today](#what-works-today).

## Principles
- **No fake features.** A feature is listed as working only after it is implemented and tested.
- **Honest labels.** AI output is shown as an *AI suggestion* with reasons and confidence. Demo
  data is marked *Synthetic data*. Automation runs are marked *Simulated*. Missing API keys or
  integrations show *Not configured* with setup steps, never a fake success.
- **Safe automation.** The AI can only propose actions from a fixed, typed catalogue. Every run
  needs approval (never by the requester), is audited, and no AI-generated shell command is ever executed.
- **Security by default.** Argon2id password hashes, short-lived JWTs with rotating refresh
  tokens, RBAC on every endpoint, append-only audit log, secrets only in environment variables.

## Architecture
Modular monolith (FastAPI) with a separate background worker, Postgres 16 + pgvector, Redis,
and a React + TypeScript frontend. Details: [overview](docs/architecture/overview.md),
[data model](docs/architecture/data-model.md), [API contract](docs/api/openapi.yaml),
[design system](docs/design-system/README.md), [ADRs](docs/adr/README.md).

| Layer | Stack |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS v4, TanStack Query, React Router, Recharts, React Hook Form + Zod, Vitest |
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy 2, Alembic |
| Data | PostgreSQL 16 + pgvector (Neon in the cloud), Redis |
| AI / ML | Gemini 2.5 Flash via an LLM gateway (Ollama fallback), bge-small-en-v1.5 embeddings, scikit-learn / XGBoost, MLflow |
| Ops | Docker, Docker Compose, GitHub Actions |

## What works today
| Area | State |
|---|---|
| Database schema (41 tables), Alembic migration, DB-level safety rules | Done, tested against real Postgres + pgvector |
| OpenAPI 3.1 contract (76 paths, 89 operations, permission per operation) | Done, contract-tested |
| Synthetic ticket generator (labelled `SYN-`, `is_synthetic`) | Done, tested |
| Health and readiness API (`/api/v1/health`, `/api/v1/health/ready`) | Done, tested |
| Design tokens and core UI components (preview page) | Done, tested |
| Docker images and Compose stack (migrate, API, web behind nginx) | Done, verified locally |
| Auth, RBAC, tickets, SLA, audit, notifications, dashboard API | Planned: Day 2 |
| Product screens | Planned: Day 3 |
| LLM gateway, AI triage, KB ingestion, RAG Copilot | Planned: Day 4 |
| ML models (classifier, SLA-breach), approval-gated automation | Planned: Day 5 |
| Security hardening, end-to-end tests | Planned: Day 6 |
| Deployment (Render + Neon + Cloudflare Pages) | Planned: Day 7 |

## Run locally
Requirements: Docker, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22.

```bash
cp .env.example .env
make up          # Postgres + pgvector and Redis
make migrate     # apply migrations
make api         # http://localhost:8000/api/v1/docs
make web         # http://localhost:5173
make check       # lint, type checks and tests
```

Or the whole stack in containers: `docker compose up --build`, then open http://localhost:8080.

## Configuration
All settings are environment variables; see [.env.example](.env.example). Optional
integrations (Gemini, SMTP) can stay empty: the app reports them as *Not configured*.
Production refuses to start with the development JWT secret or a localhost database.

## Synthetic data
`make seed-csv` writes about 6,600 synthetic tickets covering 180 days, with weekday and
business-hour patterns, priority signals in the wording, and workload-dependent resolution times.
Every row is labelled synthetic, and any metric computed from it is shown with a *Synthetic data* label.

## Roadmap (after the first release)
Log Analyzer, Troubleshooting Engine, asset management, incident forecasting and anomaly
detection, TOTP MFA and SSO (OIDC), real integrations (Active Directory, MDM, cloud), Postgres
row-level security and multi-tenant onboarding.
