# ADR 0014: Pinned runtimes and lock files

- Status: Accepted (2026-12-01, approved by the project owner as decision D14)

## Context
Reproducible builds across local, CI and hosting.

## Decision
Python 3.12 (uv with uv.lock), Node 22 (package-lock.json), Postgres 16 with pgvector 0.8, Redis 7. Docker images pin the same versions.

## Consequences
Upgrades are deliberate and visible in diffs.

## Alternatives considered
Floating versions.
