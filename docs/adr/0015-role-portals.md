# ADR 0015: Three role portals and engineer ticket scope

- Status: Accepted (2026-12-20, agreed with the project owner)

## Context
The owner asked for one sign-in with three portals: employees, IT engineers (agents) and
management (IT Manager and Owner, both full access). Engineers must see only their own
department's or support group's tickets, never other departments' data.

## Decision
- The portal follows from permissions: `dashboard.view` → management (`/manage`),
  `ticket.update` → agent (`/agent`), otherwise employee (`/portal`). Navigation shows only that
  portal's items.
- New permission `ticket.read.all_groups` (IT Manager, Owner). Without it, `ticket.read.all`
  covers only tickets of the engineer's assignment groups, tickets assigned to them and tickets
  they raised. The rule is one SQL filter (`scope_filter`) used by lists, counts, detail, related
  tickets, AI duplicate search and automation; hidden tickets answer 404.
- Engineers lose the management dashboard and analytics; IT Manager and Owner get every
  permission. A new `owner` role is created by `python -m nexops.owner` with a prompted password.
- New tickets are routed category → default group (uncategorised → Service Desk) → least-loaded
  active engineer of that group (setting `AUTO_ASSIGN`).
- Spare/part requests (`parts.approve`) and management reports are separate tables; the AI report
  draft is returned for review and never saved by itself.
- Email uses `mailto:` links so the person's own mail app sends it; no SMTP credentials.

## Consequences
Department data stays inside its team. A ticket routed to the wrong group is invisible to the
right engineers until a manager or a group member reassigns it, which is why uncategorised
tickets go to the first-line Service Desk group.

## Alternatives considered
Separate front-end apps per role (more code, same API rules); row-level security in Postgres
(planned with multi-tenancy, ADR 0012); sending email from the server (needs SMTP secrets).
