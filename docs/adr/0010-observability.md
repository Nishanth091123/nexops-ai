# ADR 0010: JSON logs, Sentry, Langfuse and MLflow

- Status: Accepted (2026-12-01, approved by the project owner as decision D10)

## Context
Production-style systems need traceable requests, errors, LLM calls and models.

## Decision
structlog JSON logs with request IDs; Sentry for errors; Langfuse for LLM traces; MLflow for experiments and model registry. Each is optional and shows `not_configured` when its variables are missing.

## Consequences
Clear operational story without requiring paid services.

## Alternatives considered
Prometheus/Grafana stack (later, if needed).
