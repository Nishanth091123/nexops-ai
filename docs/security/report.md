# Security report (Day 6)

Date: 2026-12-19. Scope: the API, the web app served by nginx, background jobs, the AI features
and the automation module. All results below are from real runs in the development container;
nothing is estimated. Demo data is synthetic.

## Results at a glance

| Check | Result |
|---|---|
| Backend tests (pytest, real PostgreSQL + Redis) | 201 passed, including 73 security tests in `backend/tests/api/security/` |
| Frontend unit tests (Vitest) | 32 passed; lint, type check, build clean |
| Playwright end-to-end (real Chrome, fresh seeded stack) | 21 passed |
| Bandit (Python SAST) | 0 issues (was 22 low: `assert` used for runtime checks, replaced) |
| pip-audit (Python dependencies) | 0 known vulnerabilities |
| npm audit (web + e2e) | 0 vulnerabilities |
| gitleaks (whole git history and working tree) | 0 leaks |
| OWASP ZAP 2.17.1, authenticated: OpenAPI import + spider + passive + active scan, ~35,000 requests | 0 High, 1 Medium (accepted, below), 1 Low (accepted), 0 server errors (HTTP 500) on the final run |

## Findings fixed on Day 6

Each was found by a test or scan written today, fixed, and now has a regression test that fails
on the old code.

| # | Finding | Found by | Impact | Fix |
|---|---|---|---|---|
| 1 | Similar-ticket search cast its tsquery to `varchar(200)`, cutting it mid-word: any long ticket description made AI classify answer **500** | ZAP active scan | Availability; no data exposure (values were always bound parameters) | User text now goes through `websearch_to_tsquery` (never errors); same for KB search |
| 2 | Each open notification stream (SSE) held a database connection for its whole life; ~15 open tabs exhausted the pool and every request timed out | Playwright suite | Denial of service by opening tabs | Stream hands its connection back before streaming |
| 3 | A client could send its own `X-Forwarded-For`; the API trusted the first entry, so rate limits and audit IPs could be spoofed | Review during ZAP setup | Rate-limit bypass, misleading audit IPs | Client IP read from the right by `TRUSTED_PROXY_HOPS` |
| 4 | Ticket text containing `</ticket>` could close its data block inside LLM prompts | LLM red-team test | Prompt injection | Data-block tags in user and document text are defanged before prompts are built |
| 5 | A NUL byte in a query or body caused a database error and **500** | Injection test | Availability | Refused with 422 (middleware + DB data-error handler) |
| 6 | 28 of 31 JSON request bodies silently ignored unknown fields | Generated schema test | Mass-assignment risk if a field is added later | Every request body now refuses unknown fields; test enforces it for new endpoints |
| 7 | nginx sent its version and duplicated security headers on API answers | ZAP / review | Information disclosure, conflicting headers | `server_tokens off`, headers only on static routes, stricter CSP, COOP, caching rules |

## Controls added on Day 6

- General rate limits per client IP (600/min) and per signed-in user (300/min), on top of the
  stricter sign-in, reset, AI, upload and automation limits. Health probes are exempt.
- Request-size limit before parsing: JSON 256 KB, uploads `MAX_UPLOAD_MB` (+ multipart framing),
  also enforced for chunked bodies.
- `Cache-Control: no-store` on every API answer.
- Swagger UI off by default in production; production refuses to start with `*`/http CORS
  origins, `COOKIE_SECURE=false` or a non-https `FRONTEND_URL` (plus the existing JWT secret and
  database checks).

## What the security suite covers

| Area | Tests |
|---|---|
| Authorization | Generated role x endpoint matrix (every route's permission read from the app; each role sent to every route it lacks: 403); every route must have a permission check or be on a reviewed list |
| Object-level access (IDOR) | Tickets, history, attachments (also cross-ticket ids), comments, escalate/reopen/rate, Copilot conversations, sessions, notifications, automation requests; internal notes never reach requesters |
| Tenant isolation | A second tenant's admin (all permissions) sees none of our tickets, users, audit log or KB |
| Injection | SQL payloads in search, filters, sort and cursor; NUL bytes; stored XSS kept as data; log-line injection via request id; long and odd text in full-text search |
| Input | Mass assignment, length limits, malformed JSON, user enumeration via password reset |
| Tokens and sessions | `alg: none`, wrong key, expired, tampered, wrong session/issuer/tenant claims, disabled user, CSRF bound to the session family, refresh token only in an HttpOnly SameSite=Strict cookie |
| Limits and headers | Per-IP and per-user 429 with `Retry-After`, oversized and chunked bodies, spoofed `X-Forwarded-For`, security headers, CORS origin check, production config validation |
| Uploads | Executables disguised as PDF/PNG, HTML, SVG, scripts, double extensions, ZIPs that are not Office files, path traversal and CRLF in file names |
| LLM (OWASP LLM Top 10) | Hostile model output (invalid categories, out-of-range scores, extra fields) is validated and never applied; data-block breakout; PII and secrets redacted before the model; hostile action proposals (unknown workflow, shell text, non-allowlisted group, unknown account) dropped; invented citations not marked verified; model text cannot change permissions or approvals |

The Playwright suite adds browser-level checks: tokens absent from `localStorage`,
`sessionStorage` and `document.cookie`; logout and back-button; XSS in tickets, comments and
Markdown articles renders as text; no `javascript:` links; disguised executable refused.

## Accepted risks and not built

- **ZAP Medium: CSP `style-src 'unsafe-inline'`.** The UI sets a few inline style attributes
  (chart sizes, progress widths). Scripts are `'self'` only, so this does not allow script
  injection. Removing it needs a nonce-based setup; left for later.
- **ZAP Low: "persistent XSS in JSON response".** The API stores text as entered and returns it
  as `application/json` with `nosniff`; the browser tests show it is rendered as text.
- Not built yet (listed in the Stage 1 plan, still open): TOTP MFA (Phase 4), ClamAV malware-scan
  hook for uploads, a database role without UPDATE/DELETE on `audit_logs` (a trigger blocks
  changes today), PII redaction with Presidio (current redaction is regex-based: emails, phones,
  card-like numbers, IPs, `password:`-style secrets).
- The LLM tests use scripted test doubles; behaviour of a live Gemini model has not been tested
  (no key yet).

## How to reproduce

```bash
make test                     # includes backend/tests/api/security
make e2e                      # Playwright, needs DEMO_PASSWORD
make security                 # Bandit, pip-audit, npm audit
```

gitleaks and the ZAP scan (`infra/security/zap-plan.yaml`) run in CI (`.github/workflows/ci.yml`,
jobs `security` and `zap`; ZAP fails the build on any High alert). The full ZAP output of the final
run is in [zap-report-day6.md](zap-report-day6.md).
