# End-to-end tests (Playwright)

Real-browser tests of the whole product: React app -> API -> PostgreSQL/pgvector + Redis, with
trained ML models and approval-gated automation on the labelled simulated environment.

One command builds a disposable stack and runs everything:

```bash
make up                                   # Postgres + Redis (or local services)
cd e2e && npm ci
npx playwright install chromium           # or set CHROME_PATH=/usr/bin/google-chrome
DEMO_PASSWORD='choose-a-dev-password' npx playwright test
```

What `npx playwright test` starts (see `playwright.config.ts`):

| Process | Port | Notes |
|---|---|---|
| `support/fake_llm.py` | 9900 | Scripted **test-double** LLM (canned replies). Checks the plumbing, never model quality. |
| `support/stack.sh` | 8100 | Drops and rebuilds the `nexops_e2e` database, migrates, seeds the synthetic demo data, trains the models, scores SLA risk, then serves the API. Never touches your dev database. |
| Vite dev server | 5180 | Proxies `/api` to :8100. |

The stack raises sign-in and API rate limits (many browser sign-ins from one IP); production keeps
the defaults. Reset and invitation emails land in `backend/var/e2e-mailbox` (labelled dev mailbox,
SMTP is not configured) and the tests read the links from there.

| Spec | Covers |
|---|---|
| `auth.spec.ts` | Wrong password (no account enumeration), session restore, tokens kept out of JS storage, HttpOnly/SameSite cookie, logout, forgot/reset password, invitation + single-use link |
| `ticket-lifecycle.spec.ts` | Flow 1: employee submits with AI preview -> engineer accepts triage, assigns, internal note + reply, resolves -> employee sees result (not the note), rates -> admin audit trail; dashboard and list filters |
| `rbac.spec.ts` | Employee and engineer navigation and direct-URL limits; another employee's ticket shows not found |
| `browser-security.spec.ts` | Stored XSS in tickets, comments and Markdown articles renders as text; no `javascript:` links |
| `ai-knowledge.spec.ts` | KB visibility, search, rating; Copilot streaming with citations, feedback, ticket from chat; triage override; cited solution steps; document upload + indexing; disguised executable refused |
| `automation-ml.spec.ts` | Copilot proposal -> request -> second-person approval -> simulated run; read-only auto-approval; failed run + retry; no self-approval; employees locked out; SLA-risk scores and model metrics vs baseline |

Each test also fails on any browser console error, page error or unexpected dialog. Reports:
`playwright-report/` (HTML) and `test-results/` (traces and screenshots of failures).
