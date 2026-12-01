# ADR 0012: Shared schema with tenant_id; row-level security later

- Status: Accepted (2026-12-01, approved by the project owner as decision D12)

## Context
Only one tenant exists now, but enterprise SaaS needs isolation later.

## Decision
Every business table has a non-null, indexed `tenant_id` (enforced by a migration test). Repositories always filter by the caller's tenant. Postgres row-level security is a roadmap item.

## Consequences
Cheap now, no rewrite later.

## Alternatives considered
Schema per tenant; database per tenant.
