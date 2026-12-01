# ADR 0006: Own JWT auth with refresh rotation; TOTP and OIDC later

- Status: Accepted (2026-12-01, approved by the project owner as decision D6)

## Context
We need secure auth now without an external identity provider.

## Decision
Argon2id password hashes, 15-minute access JWTs, refresh tokens in HttpOnly SameSite=Strict cookies stored only as hashes, rotation with reuse detection by token family, account lockout, and CSRF header on refresh. TOTP MFA and OIDC SSO are roadmap items.

## Consequences
Full control and testability; more code to own than a hosted provider.

## Alternatives considered
Auth0/Clerk (external dependency and cost).
