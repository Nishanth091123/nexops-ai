# NexOps AI

An AI-assisted IT Service Management platform: ticketing with SLAs, AI triage, a
knowledge-base Copilot with citations, SLA-breach prediction, and approval-gated automation.

> **Status: in development (Day 4 of 7).** Sign-in, roles, the full ticket lifecycle with SLAs,
> notifications, audit log, a live dashboard, the administration area, the knowledge base, AI triage
> suggestions and the RAG Copilot work end to end. The AI features need an API key (Gemini, or any
> OpenAI-compatible model); without one they show *Not configured*. ML models and automation are
> not built yet and are not shown in the app.
> See [What works today](#what-works-today).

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
| AI / ML | Gemini 3.8 Flash via an LLM gateway (OpenAI-compatible fallback such as Ollama), Celery jobs, Postgres full-text + pgvector hybrid search, optional bge-small-en-v1.5 embeddings, scikit-learn / XGBoost, MLflow |
| Ops | Docker, Docker Compose, GitHub Actions |

## What works today
| Area | State |
|---|---|
| Database schema (41 tables), Alembic migration, DB-level safety rules | Done, tested against real Postgres + pgvector |
| OpenAPI 3.1 contract, permission per operation | Done, implemented routes are contract-tested |
| Auth: Argon2id, 15-min JWT + rotating refresh cookie (reuse detection), CSRF, lockout, rate limits, password reset, invitations, session list/revoke | Done, tested |
| RBAC: Employee, IT Engineer, IT Admin; permission checked on every endpoint (test enumerates all routes) | Done, tested |
| Tickets: create (idempotent), list with filters + cursor paging, state machine, assign, escalate, resolve, reopen, rating, comments and internal notes, attachments (type-sniffed), history, links | Done, tested |
| SLA policies per priority (24x7), pause while waiting on user, at-risk / breached / met states | Done, tested |
| Append-only audit log (DB trigger) with filters; in-app notifications with live updates (SSE) | Done, tested |
| Dashboard API (KPIs vs previous period, trends, categories, workload, activity) and CSV export (formula-injection safe) | Done, tested; values computed live from the database |
| Admin API: users, roles, departments, categories, SLA policies, integration status | Done, tested |
| Screens: sign-in, forgot/reset password, accept invitation, dashboard, ticket list, new ticket, ticket detail, profile & sessions | Done, tested in a real browser against the seeded API |
| Administration screens: users and invitations, roles and permissions, departments, categories, SLA policies, integration status with live test, audit log with change diff | Done, tested in a real browser (`e2e/smoke`) |
| Synthetic ticket generator and demo seed (labelled `is_synthetic`, *Synthetic data* badge) | Done, tested |
| Health/readiness API, Docker images, Compose stack, CI | Done |
| LLM gateway: Gemini REST then OpenAI-compatible fallback, PII redaction before sending, timeouts, retries, structured JSON output, versioned prompts, one usage row per call (`GET /admin/ai-usage`) | Done, tested with mocked HTTP; **not yet run against a live Gemini key** |
| AI triage: category, priority, severity, group with reasons and confidence; live preview while typing; suggestions on new tickets via a background job; engineers accept, correct or reject (history + audit); never auto-applied | Done, tested |
| Knowledge base: articles (Markdown), PDF/DOCX/TXT/MD upload with background indexing, page-aware chunks, prompt-injection screening, hybrid search (full-text + pgvector, RRF), visibility (IT-only articles), ratings | Done, tested. Semantic search needs the optional embedding model; without it search runs keyword-only and says so |
| RAG Copilot: streamed answers (SSE) only from retrieved articles, citations, "grounded" check, refuses to guess when nothing matches, feedback, escalate to a ticket with an AI summary | Done, tested |
| Suggested solutions for engineers from KB articles and similar resolved tickets, with numbered citations | Done, tested |
| ML models (classifier, SLA-breach), approval-gated automation | Planned: Day 5 |
| Security hardening, end-to-end tests | Planned: Day 6 |
| Deployment (Render + Neon + Cloudflare Pages) | Planned: Day 7 |

Fields reserved for later days are returned as `null` and never filled with made-up values:
`sla_risk_score` (Day 5) and the ML half of triage (`sources.ml`, Day 5). Integrations without keys
(Gemini, fallback LLM, embeddings, SMTP) report *Not configured* with setup steps on
`GET /api/v1/admin/integrations`.

"Grounded" (shown as *Cites sources*) means every substantive line of an AI answer cites a
retrieved knowledge source. It does not mean the answer was checked to be correct; answers
without full citations are labelled *Not verified*.

## Screenshots
Taken against the seeded demo database (synthetic data): [dashboard](docs/screenshots/dashboard.png),
[ticket queue](docs/screenshots/tickets.png), [profile & sessions](docs/screenshots/profile.png),
admin [users](docs/screenshots/admin-users.png), [roles](docs/screenshots/admin-roles.png),
[categories](docs/screenshots/admin-categories.png), [SLA](docs/screenshots/admin-sla.png),
[integrations](docs/screenshots/admin-integrations.png), [audit log](docs/screenshots/admin-audit.png),
[knowledge base](docs/screenshots/kb.png), [article](docs/screenshots/kb-article.png),
[Copilot without a key](docs/screenshots/copilot-not-configured.png).
The AI screenshots ([Copilot](docs/screenshots/copilot.png), [new-ticket preview](docs/screenshots/new-ticket-ai.png),
[ticket AI panel](docs/screenshots/ticket-ai.png)) were taken with the scripted **test double**
`e2e/smoke/fake_llm.py` as the model (its name, `scripted-test-double`, is visible in them):
they show the real UI and pipeline, not the answer quality of a real model.
Browser smoke checks live in [e2e/smoke](e2e/smoke/README.md).

## Run locally
Requirements: Docker, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22.

```bash
cp .env.example .env   # then set SEED_DEMO_PASSWORD (12+ characters) for demo accounts
make up          # Postgres + pgvector and Redis
make migrate     # apply migrations
make seed        # reference data + synthetic demo users and ~90 days of tickets
make api         # http://localhost:8000/api/v1/docs
make worker      # background jobs: document indexing, AI triage (or set JOBS_EAGER=true)
make web         # http://localhost:5173
make check       # lint, type checks and tests
```

Or the whole stack in containers: `docker compose up --build`, then
`docker compose --profile demo run --rm seed` for demo data, and open http://localhost:8080.

### Demo accounts (synthetic, development only)
All use the password you set in `SEED_DEMO_PASSWORD`. The seed refuses to create them in production.

| Role | Email |
|---|---|
| IT Admin | priya.raman@demo.example.com |
| IT Engineer | arjun.mehta@demo.example.com (and 7 more engineers) |
| Employee | karthik.subramanian@demo.example.com (and 9 more employees) |

Without SMTP settings, password-reset and invitation emails are written to `backend/var/dev-mailbox/`
as `.eml` files marked as development copies.

## Configuration
All settings are environment variables; see [.env.example](.env.example). Optional
integrations (Gemini, SMTP) can stay empty: the app reports them as *Not configured*.

To turn on the AI features, set `GEMINI_API_KEY` (from Google AI Studio) and restart the API and
worker. Or point `FALLBACK_LLM_BASE_URL` / `FALLBACK_LLM_MODEL` at any OpenAI-compatible server,
for example a local Ollama. For semantic search, run `uv sync --extra embeddings` and set
`EMBEDDINGS_ENABLED=true` (the model is downloaded from Hugging Face on first use).
Production refuses to start with the development JWT secret or a localhost database.

## Synthetic data
`make seed-csv` writes about 6,600 synthetic tickets covering 180 days, with weekday and
business-hour patterns, priority signals in the wording, and workload-dependent resolution times.
Every row is labelled synthetic, and any metric computed from it is shown with a *Synthetic data* label.

## Roadmap (after the first release)
Log Analyzer, Troubleshooting Engine, asset management, incident forecasting and anomaly
detection, TOTP MFA and SSO (OIDC), real integrations (Active Directory, MDM, cloud), Postgres
row-level security and multi-tenant onboarding.
