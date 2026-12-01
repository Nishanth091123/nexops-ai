# ADR 0003: Automation runs against a labelled simulated IT environment

- Status: Accepted (2026-12-01, approved by the project owner as decision D3)

## Context
Real Active Directory, MDM or cloud admin APIs are not available, and the master prompt forbids faking integrations or running arbitrary AI-generated commands.

## Decision
Workflows are a fixed catalogue of typed actions (e.g. reset password, unlock account, restart service) with JSON-schema parameters. Execution goes through approval, then a simulated adapter that records every step with `is_simulated = true`, shown as "Simulated" in the UI. Real adapters exist as interfaces that report "Not configured" until credentials are set. The AI can only propose a catalogue action; it never produces or runs shell commands.

## Consequences
Safe, honest demo of the full approval flow. Adding a real integration means implementing one adapter.

## Alternatives considered
Running real scripts (unsafe); mocking success silently (dishonest).
