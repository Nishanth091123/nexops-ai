# NexOps AI

An AI-assisted IT Service Management platform: ticketing with SLAs, AI triage, a
knowledge-base Copilot with citations, SLA-breach prediction, and approval-gated automation.

> **Status: core product complete; free-tier deployment (Cloudflare Pages + Render + Neon) in [docs/deploy.md](docs/deploy.md).** Sign-in, roles, the full ticket lifecycle with SLAs,
> notifications, audit log, a live dashboard, the administration area, the knowledge base, AI triage,
> the RAG Copilot, trained ML models (ticket classifier, SLA-breach risk) and approval-gated
> automation work end to end. LLM features need an API key (Gemini, or any OpenAI-compatible
> model); without one they show *Not configured*. Models are trained on synthetic data, and
> automation acts on a labelled simulated IT environment, not real systems. Day 6 added security
> hardening, a 73-test security suite, a Playwright browser suite and an OWASP ZAP scan:
> see the [security report](docs/security/report.md). Day 7 added assignment-group management,
> resending invitations, and a database storage option so uploads and models survive hosts whose
> disk is wiped on restart. The portals stage added one sign-in with three role portals (below).
> See [What works today](#what-works-today).

## Three portals, one sign-in
NexOps AI is the IT service desk of **Praganya Tech Solutions**. After sign-in each person
lands in the portal for their role, and the API enforces the same limits (a hidden screen is
never the only protection).

| Portal | Who | Home | What they see |
|---|---|---|---|
| Employee portal | Employees | `/portal` | Raise tickets by service, a progress timeline (submitted, assigned to whom, in progress, resolved), the engineer's expected fix date, a chat with IT, *Waiting on you* (pauses the SLA), bell notifications, help center, Copilot |
| Agent workspace | IT engineers | `/agent` | Only tickets of their own support groups (others return *not found*), queues sorted by priority, auto-assignment (category → group → least-loaded engineer), expected fix date, three tabs per ticket: *Employee chat* (reply vs internal note), *Requirements* (spare/part requests: requested → approved → ordered → received) and *Management report* (issue, root cause, fix, parts, time; optional AI draft, labelled, never saved without review) |
| Management console | IT Manager and Owner (full access) | `/manage` | Clickable dashboard (every card, chart and number opens the tickets behind it), critical-issues banner (P1, SLA breached, open > 7 days), departments & teams view, approvals inbox (parts and automation; nobody approves their own request), reports with CSV export, reassignment, comments with a *Manager* badge, administration |

Every ticket has an **Email** button that opens the mail app on the person's own computer
(`mailto:`) with the right person, subject and ticket summary filled in. NexOps does not
send the email itself, so no mail password or SMTP setup is needed.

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
| Database schema (45 tables), Alembic migration, DB-level safety rules | Done, tested against real Postgres + pgvector |
| OpenAPI 3.1 contract, permission per operation | Done, implemented routes are contract-tested |
| Auth: Argon2id, 15-min JWT + rotating refresh cookie (reuse detection), CSRF, lockout, rate limits, password reset, invitations, session list/revoke | Done, tested |
| RBAC: Employee, IT Engineer, IT Manager, Owner; permission checked on every endpoint (test enumerates all routes); engineers scoped to their own support groups | Done, tested |
| Three role portals, auto-assignment, expected fix date, part requests with approval, management reports (AI draft labelled), management drill-down, mailto Email buttons | Done, tested (API, vitest, Playwright) |
| Tickets: create (idempotent), list with filters + cursor paging, state machine, assign, escalate, resolve, reopen, rating, comments and internal notes, attachments (type-sniffed), history, links | Done, tested |
| SLA policies per priority (24x7), pause while waiting on user, at-risk / breached / met states | Done, tested |
| Append-only audit log (DB trigger) with filters; in-app notifications with live updates (SSE) | Done, tested |
| Dashboard API (KPIs vs previous period, trends, categories, workload, activity) and CSV export (formula-injection safe) | Done, tested; values computed live from the database |
| Admin API: users, roles, departments, categories, assignment groups (members must be IT staff; a group with open tickets cannot be deleted), SLA policies, integration status, resend invitation (old links stop working) | Done, tested |
| Screens: sign-in, forgot/reset password, accept invitation, dashboard, ticket list, new ticket, ticket detail, profile & sessions | Done, tested in a real browser against the seeded API |
| Administration screens: users, invitations and resending them, roles and permissions, departments, categories, assignment groups and their members, SLA policies, integration status with live test, audit log with change diff | Done, tested in a real browser (Playwright, `e2e/`) |
| Synthetic ticket generator and demo seed (labelled `is_synthetic`, *Synthetic data* badge) | Done, tested |
| Health/readiness API, Docker images, Compose stack, CI | Done |
| LLM gateway: Gemini REST then OpenAI-compatible fallback, PII redaction before sending, timeouts, retries, structured JSON output, versioned prompts, one usage row per call (`GET /admin/ai-usage`) | Done, tested with mocked HTTP; **not yet run against a live Gemini key** |
| AI triage: category, priority, severity, group with reasons and confidence; live preview while typing; suggestions on new tickets via a background job; engineers accept, correct or reject (history + audit); never auto-applied | Done, tested |
| Knowledge base: articles (Markdown), PDF/DOCX/TXT/MD upload with background indexing, page-aware chunks, prompt-injection screening, hybrid search (full-text + pgvector, RRF), visibility (IT-only articles), ratings | Done, tested. Semantic search needs the optional embedding model; without it search runs keyword-only and says so |
| RAG Copilot: streamed answers (SSE) only from retrieved articles, citations, "grounded" check, refuses to guess when nothing matches, feedback, escalate to a ticket with an AI summary | Done, tested |
| Suggested solutions for engineers from KB articles and similar resolved tickets, with numbered citations | Done, tested |
| ML ticket classifier (TF-IDF + logistic regression) joins AI triage; works without an LLM and says so in its reasons | Done, tested. Trained on synthetic tickets; beats a majority-class baseline (see [report](ml/evaluation/report.md)) |
| SLA-breach model (XGBoost) with per-ticket feature contributions, re-scored every 5 minutes (Celery beat), shown to IT staff on tickets, dashboard and `GET /predictions/sla-risk` | Done, tested. Trained on synthetic tickets; ROC AUC 0.949 vs 0.813 baseline on a time-based test split |
| Model registry: versioned joblib artifacts with SHA-256 check before loading, promotion only when a model beats its baseline, optional MLflow tracking, admin *ML models* page | Done, tested (tampered file is refused) |
| Approval-gated automation: 7 typed workflows (check status, unlock, force password reset, add to allowlisted group, restart service, clear print queue, disable account), risk levels, no self-approval (also a DB constraint), high risk needs an automation admin, 24 h expiry, retries, audit + notifications + ticket history | Done, tested. Runs against the **simulated** environment only; no real directory/server adapter exists yet |
| Copilot action proposals: the model may pick one catalogue workflow; the server validates it; the user must click *Submit for approval* | Done, tested with the scripted test double |
| Security hardening: general per-IP and per-user rate limits, request-size limits, strict request schemas (unknown fields refused), `no-store` API caching, spoof-proof client IP behind proxies, prompt data-block escaping, hardened nginx headers/CSP, production config checks | Done, tested ([security report](docs/security/report.md)) |
| Security test suite: generated role x endpoint matrix, IDOR and cross-tenant probes, SQL/NUL/XSS injection, mass assignment, upload abuse, token forgery, CSRF, rate limits, LLM red-team (hostile model output, prompt injection, PII) | Done: 73 tests, all passing |
| Playwright end-to-end suite (26 tests) on a freshly built, seeded stack: auth flows, full ticket lifecycle across roles, RBAC, browser XSS, KB + Copilot, automation approvals, ML, admin | Done, all passing; also runs in CI |
| Scans: Bandit, pip-audit, npm audit, gitleaks, OWASP ZAP authenticated active scan | Done: no open High findings (see report); all run in CI |
| Service desk UX: employee self-service portal (search help, request by service, open requests, help articles); agent queues with live counts (My work, My groups, Unassigned, SLA at risk, SLA breached, All open); response/resolution SLA timers on tickets; Assign to me | Done, tested (API, vitest, Playwright) |
| File storage: local disk, or `STORAGE_BACKEND=database` which also keeps every upload and model artifact in Postgres (`stored_blobs`) and restores it, checksum-verified, when the disk was wiped | Done, tested (wiped-disk and tampered-copy tests) |
| Deployment (Render + Neon + Cloudflare Pages) | On hold by the project owner's choice; done as the last step |

Until `make train` has run, `sla_risk_score` is `null`, triage uses the LLM only, and
`GET /predictions/sla-risk` answers `model_state: not_trained`; nothing is filled with made-up values. Integrations without keys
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
`e2e/support/fake_llm.py` as the model (its name, `scripted-test-double`, is visible in them):
they show the real UI and pipeline, not the answer quality of a real model.
Day 5: [dashboard with breach risk and approvals](docs/screenshots/dashboard-day5.png),
[ticket breach-risk card](docs/screenshots/ticket-sla-risk.png), [ML models](docs/screenshots/admin-ml-models.png),
[workflow catalogue](docs/screenshots/automation-catalogue.png), [approved run](docs/screenshots/automation-request-approved.png),
[failed run with retry](docs/screenshots/automation-failed-retry.png), [simulated environment](docs/screenshots/automation-environment.png),
[Copilot action proposal](docs/screenshots/copilot-action-proposal.png) (test double as the model).
The Playwright end-to-end suite lives in [e2e](e2e/README.md).

## Run locally
Requirements: Docker, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22.

```bash
cp .env.example .env   # then set SEED_DEMO_PASSWORD (12+ characters) for demo accounts
make up          # Postgres + pgvector and Redis
make migrate     # apply migrations
make seed        # reference data + synthetic demo users and ~90 days of tickets
make train       # train the classifier + SLA model (synthetic data), writes ml/evaluation/report.md
make api         # http://localhost:8000/api/v1/docs
make worker      # background jobs: indexing, AI triage, SLA scoring, automation (or JOBS_EAGER=true)
make beat        # schedules SLA re-scoring (5 min) and approval expiry (10 min)
make web         # http://localhost:5173
make check       # lint, type checks and tests
make e2e         # Playwright browser suite on its own fresh e2e database (set DEMO_PASSWORD)
make security    # Bandit, pip-audit, npm audit
```

Or the whole stack in containers: `docker compose up --build`, then
`docker compose --profile demo run --rm seed` for demo data,
`docker compose --profile ml run --rm train` for the models, and open http://localhost:8080.

### Windows (CMD, without make)
Three CMD windows, from the project folder (Docker Desktop running):

```bat
scripts\windows\start-db.cmd      &rem Postgres + Redis in Docker
scripts\windows\create-owner.cmd  &rem once: creates the Owner account (asks email, name, password)
scripts\windows\start-api.cmd     &rem migrations + role sync, then the API on 127.0.0.1:8000
scripts\windows\start-web.cmd   &rem the web app on http://localhost:5173
scripts\windows\check.cmd       &rem health and response times; newest tickets
```

`create-owner.cmd` (or `python -m nexops.owner`) asks for the password with hidden input and
stores only its Argon2id hash in your local database; the password is never written to a file.
Run it again to reset the Owner password.

Use `127.0.0.1`, not `localhost`, in `DATABASE_URL` and `REDIS_URL`: Docker publishes the
databases on IPv4 only, and on Windows each refused IPv6 attempt costs about two seconds.

### Demo accounts (synthetic, development only)
All use the password you set in `SEED_DEMO_PASSWORD`. The seed refuses to create them in production.

| Role | Email |
|---|---|
| IT Manager | priya.raman@demo.example.com |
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

ML: `MODEL_DIR` holds trained artifacts (each is checksum-verified before loading),
`MLFLOW_TRACKING_URI` (default a local SQLite file, `off` to disable; needs `uv sync --extra ml`),
`SLA_RISK_THRESHOLD` (0.3, chosen on the test split). Automation: `APPROVAL_TTL_HOURS` (24).

Storage: `STORAGE_DIR` (local files) and `STORAGE_BACKEND` (`local`, or `database` for hosts
whose disk is wiped on every restart, such as free container plans). With `database`, files are
still read from disk; a missing file is restored from Postgres first, and a copy whose checksum no
longer matches is refused.

## Synthetic data
`make seed-csv` writes about 6,600 synthetic tickets covering 180 days, with weekday and
business-hour patterns, priority signals in the wording, and workload-dependent resolution times.
Every row is labelled synthetic, and any metric computed from it is shown with a *Synthetic data* label.

## Roadmap (after the first release)
Log Analyzer, Troubleshooting Engine, asset management, incident forecasting and anomaly
detection, TOTP MFA and SSO (OIDC), real integrations (Active Directory, MDM, cloud), Postgres
row-level security and multi-tenant onboarding.
