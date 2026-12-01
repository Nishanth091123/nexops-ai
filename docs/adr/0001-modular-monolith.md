# ADR 0001: Modular monolith with a separate worker

- Status: Accepted (2026-12-01, approved by the project owner as decision D1)

## Context
A one-week build with one developer needs one deployable API, but the master prompt asks for six AI services with clear boundaries.

## Decision
One FastAPI application organised as modules (identity, tickets, sla, knowledge, analytics, notifications, admin, audit) and six AI service packages, each split into api / application / domain / infrastructure layers. Long-running work (embeddings, ingestion, ML training, automation runs) runs in a separate Celery worker process built from the same codebase.

## Consequences
Simple deploy and local setup; module boundaries are enforced by package layout and reviews, not by the network. A module can be extracted into its own service later because it only talks to others through application-layer interfaces.

## Alternatives considered
Microservices from day one (too much ops overhead for the timeline).
