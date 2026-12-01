# ADR 0002: Build the core ticket lifecycle before AI features

- Status: Accepted (2026-12-01, approved by the project owner as decision D2)

## Context
AI triage, Copilot and predictions all depend on real tickets, users, SLAs and audit history.

## Decision
Days 1–3 deliver auth, RBAC, tickets, SLA, audit, notifications, dashboard and the frontend. AI features start on Day 4 on top of that.

## Consequences
The app is useful without any API key. AI features enhance an already working workflow instead of hiding gaps.

## Alternatives considered
AI-first prototype (fast demo, weak foundation).
