# ADR 0013: Testing strategy

- Status: Accepted (2026-12-01, approved by the project owner as decision D13)

## Context
The master prompt requires that nothing is claimed to work until it is tested.

## Decision
Pytest with httpx for API tests against a real Postgres + pgvector (Docker locally, a service container in CI; Testcontainers optional). Contract tests keep docs/api/openapi.yaml valid. Vitest for components, Playwright for end-to-end flows, an evaluation set for AI quality (classification accuracy, retrieval hit rate, groundedness), and an OWASP ZAP baseline scan before release.

## Consequences
Real database behaviour (constraints, triggers, pgvector) is tested, not mocked.

## Alternatives considered
SQLite in tests (misses Postgres features).
