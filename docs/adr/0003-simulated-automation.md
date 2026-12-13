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

## Implementation notes (Day 5, 2026-12-13)
- The catalogue lives in code (`services/workflow_automation/catalogue.py`): 7 workflows, each with a
  pydantic parameter model (`extra="forbid"`), a risk level and fixed, idempotent steps. Targets are
  checked against the simulated environment when the request is made.
- Read-only workflows (check account status) are approved automatically and marked `auto_approved`;
  everything else needs a recorded approval by someone other than the requester (CHECK constraint
  `no_self_approval`). High-risk workflows need `automation.configure`.
- The simulated environment is three tables (`sim_accounts`, `sim_hosts`, `sim_printers`); accounts
  mirror platform users, hosts and printers are fictional. Admins can reset it.
- Copilot proposals: the model only names a catalogue key and target ids (accounts are listed to
  the model as opaque ids because emails are redacted); the server validates them and the user must
  submit the request.
- Not built yet: the real-adapter interface that would report *Not configured*. Today the only
  target is the simulated environment, which the integration status says plainly.
