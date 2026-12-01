# ADR 0009: Render (API + worker), Neon (Postgres), Cloudflare Pages or Vercel (web)

- Status: Accepted (2026-12-01, approved by the project owner as decision D9)

## Context
Free or low-cost hosting suitable for a portfolio demo.

## Decision
Docker images for API and worker on Render, Neon serverless Postgres with pgvector, static frontend on Cloudflare Pages or Vercel. Secrets live only in platform environment variables.

## Consequences
Cheap and simple; cold starts on free tiers are expected and documented.

## Alternatives considered
Kubernetes (overkill); a single VM (more ops).
