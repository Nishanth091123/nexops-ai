"""SLA rules (24x7 clock in the 7-day scope; business-hour calendars are a later phase).

- Due times = created_at + policy minutes for the ticket's priority.
- While a ticket waits on the requester the SLA clock is paused; on resume, due times move
  forward by the paused duration.
- A ticket is *at risk* when less than ``AT_RISK_FRACTION`` of its resolution window remains.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal, Protocol

AT_RISK_FRACTION = 0.25
SlaState = Literal["ok", "at_risk", "breached", "met", "paused"]


class SlaTicket(Protocol):
    status: str
    created_at: datetime
    resolution_due_at: datetime | None
    resolved_at: datetime | None
    closed_at: datetime | None
    sla_paused_since: datetime | None


def due_times(
    created_at: datetime, response_minutes: int, resolution_minutes: int, paused_seconds: int = 0
) -> tuple[datetime, datetime]:
    shift = timedelta(seconds=paused_seconds)
    return (
        created_at + timedelta(minutes=response_minutes) + shift,
        created_at + timedelta(minutes=resolution_minutes) + shift,
    )


def sla_state(ticket: SlaTicket, now: datetime) -> SlaState:
    due = ticket.resolution_due_at
    finished = ticket.resolved_at or (ticket.closed_at if ticket.status == "closed" else None)
    if ticket.status in ("resolved", "closed"):
        if due is None or finished is None:
            return "met"
        return "met" if finished <= due else "breached"
    if ticket.sla_paused_since is not None:
        return "paused"
    if due is None:
        return "ok"
    if now > due:
        return "breached"
    window = (due - ticket.created_at).total_seconds()
    remaining = (due - now).total_seconds()
    if window > 0 and remaining <= window * AT_RISK_FRACTION:
        return "at_risk"
    return "ok"


NUMBER_PREFIX = "PD-"
LEGACY_PREFIXES = ("NX-",)  # numbers shown before the PraganyaDesk rename still work


def format_number(number: int) -> str:
    return f"{NUMBER_PREFIX}{number:06d}"


def parse_number(text: str) -> int | None:
    cleaned = text.strip().upper().removeprefix("#")
    for prefix in (NUMBER_PREFIX, *LEGACY_PREFIXES):
        cleaned = cleaned.removeprefix(prefix)
    return int(cleaned) if cleaned.isdigit() and len(cleaned) <= 12 else None
