"""Deterministic synthetic IT-support data generator.

Everything produced here is SYNTHETIC DEMO DATA. Each record carries ``is_synthetic=True`` and
the UI labels it as such. The generator is used to seed demo environments, to build ML training
data (no real ticket history exists yet) and to create evaluation sets.

Realism built in, so models have genuine signal to learn rather than random noise:
- weekday/business-hour seasonality and a few category-specific incident spikes (outages),
- priority depends on category, wording urgency, and the requester's role,
- resolution time depends on category, priority and the assignment group's open workload,
- SLA breach is derived from those resolution times and the SLA policy, never sampled directly.
"""

from __future__ import annotations

import csv
import random
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

PRIORITIES = ("P1", "P2", "P3", "P4")

# Default SLA targets in minutes (response, resolution); mirrors the seeded sla_policies.
DEFAULT_SLA_MINUTES: dict[str, tuple[int, int]] = {
    "P1": (15, 4 * 60),
    "P2": (60, 8 * 60),
    "P3": (4 * 60, 3 * 24 * 60),
    "P4": (8 * 60, 5 * 24 * 60),
}

ASSIGNMENT_GROUPS = {
    "Hardware": "Desktop Support",
    "Software": "Application Support",
    "Network": "Network Operations",
    "Access": "Identity & Access",
    "Security": "Security Operations",
    "Other": "Service Desk",
}


@dataclass(frozen=True)
class Template:
    category: str
    subcategory: str
    titles: tuple[str, ...]
    descriptions: tuple[str, ...]
    # Weights for P1..P4 before wording/role adjustments.
    priority_weights: tuple[float, float, float, float]
    severity: str
    base_hours: float  # median hours to resolve at P3 with normal workload


TEMPLATES: tuple[Template, ...] = (
    Template(
        "Hardware",
        "Laptop",
        (
            "Laptop very slow",
            "Laptop not turning on",
            "Laptop overheating",
            "Laptop battery drains quickly",
        ),
        (
            "My {device} is very slow and applications are not responding since {when}.",
            "My {device} will not power on. I tried holding the power button and charging it.",
            "The {device} gets very hot and the fan is loud, then it shuts down.",
            "Battery on my {device} drops from 100% to 20% in about an hour.",
        ),
        (0.05, 0.25, 0.5, 0.2),
        "medium",
        10,
    ),
    Template(
        "Hardware",
        "Printer",
        ("Printer not working", "Printer paper jam", "Cannot connect to printer"),
        (
            "The printer on {floor} shows offline and my documents stay in the queue.",
            "Printer on {floor} keeps jamming and shows error {code}.",
            "I cannot add the {floor} printer, it is not listed on my laptop.",
        ),
        (0.02, 0.13, 0.55, 0.3),
        "low",
        6,
    ),
    Template(
        "Hardware",
        "Peripherals",
        ("Monitor flickering", "Keyboard not working", "Docking station issue"),
        (
            "My external monitor flickers and goes black every few minutes.",
            "Several keys on my keyboard stopped working.",
            "The docking station does not detect my second monitor or USB devices.",
        ),
        (0.01, 0.09, 0.5, 0.4),
        "low",
        8,
    ),
    Template(
        "Software",
        "Email",
        ("Outlook not syncing", "Cannot send emails", "Mailbox full"),
        (
            "Outlook is not syncing new emails since {when}. Webmail works fine.",
            "Emails stay in my outbox and I get error {code} when sending.",
            "I get a warning that my mailbox is full and cannot receive emails.",
        ),
        (0.05, 0.3, 0.5, 0.15),
        "medium",
        5,
    ),
    Template(
        "Software",
        "Business application",
        ("{app} crashes on start", "{app} error when saving", "{app} is very slow"),
        (
            "{app} crashes immediately when I open it. I reinstalled but it still fails.",
            "When I save in {app} I get error {code} and lose my changes.",
            "{app} takes minutes to load each screen since {when}.",
        ),
        (0.1, 0.35, 0.45, 0.1),
        "high",
        12,
    ),
    Template(
        "Software",
        "Installation",
        ("Need {app} installed", "Software installation failed", "License expired for {app}"),
        (
            "Please install {app} on my laptop for a project starting {when}.",
            "Installation of {app} fails at 90% with error {code}.",
            "{app} says my license has expired and I cannot open files.",
        ),
        (0.0, 0.05, 0.45, 0.5),
        "low",
        20,
    ),
    Template(
        "Network",
        "Wi-Fi",
        ("Wi-Fi disconnected", "Wi-Fi keeps dropping", "Slow Wi-Fi on {floor}"),
        (
            "Wi-Fi keeps disconnecting on {floor} every few minutes since {when}.",
            "I cannot connect to the office Wi-Fi, it says authentication failed.",
            "The Wi-Fi on {floor} is extremely slow, video calls keep freezing.",
        ),
        (0.08, 0.35, 0.45, 0.12),
        "medium",
        7,
    ),
    Template(
        "Network",
        "VPN",
        ("VPN not connecting", "VPN disconnects frequently"),
        (
            "VPN fails to connect from home with error {code}.",
            "My VPN drops every 10 minutes and I lose access to internal systems.",
        ),
        (0.1, 0.4, 0.4, 0.1),
        "high",
        6,
    ),
    Template(
        "Network",
        "DNS",
        ("Internal sites not loading", "Cannot resolve server name"),
        (
            "Internal websites do not load but the internet works. Error: site can't be reached.",
            "I get 'server not found' for {app} but colleagues can access it.",
        ),
        (0.15, 0.4, 0.35, 0.1),
        "high",
        5,
    ),
    Template(
        "Access",
        "Password",
        ("Password reset request", "Forgot password", "Password expired"),
        (
            "I forgot my password and cannot log in to my laptop.",
            "My password expired and the reset page shows error {code}.",
            "Please reset my password, I am locked out after a holiday.",
        ),
        (0.03, 0.3, 0.5, 0.17),
        "medium",
        2,
    ),
    Template(
        "Access",
        "Account locked",
        ("Account locked", "Cannot log in"),
        (
            "My account is locked after several failed attempts.",
            "I cannot log in to {app}; it says my account is disabled.",
        ),
        (0.05, 0.4, 0.45, 0.1),
        "medium",
        2,
    ),
    Template(
        "Access",
        "Permissions",
        ("Need access to shared folder", "Access request for {app}"),
        (
            "I need access to the {team} shared folder for a new project.",
            "Please grant me access to {app}; my manager has approved it.",
        ),
        (0.0, 0.05, 0.45, 0.5),
        "low",
        16,
    ),
    Template(
        "Security",
        "Phishing",
        ("Suspicious email received", "Clicked a phishing link"),
        (
            "I received an email asking me to confirm my password. It looks suspicious.",
            "I clicked a link in an email and entered my credentials before noticing it was fake.",
        ),
        (0.35, 0.45, 0.15, 0.05),
        "critical",
        4,
    ),
    Template(
        "Other",
        "General question",
        ("How do I set up {app}?", "Request for new equipment"),
        (
            "How do I set up {app} on my phone?",
            "I would like to request a second monitor for my desk.",
        ),
        (0.0, 0.02, 0.38, 0.6),
        "low",
        24,
    ),
)

SLOTS = {
    "device": ("laptop", "Dell laptop", "ThinkPad", "MacBook", "work laptop"),
    "when": ("this morning", "yesterday", "the last update", "Monday", "two days ago"),
    "floor": ("the 3rd floor", "the 5th floor", "Building B", "the ground floor"),
    "code": ("0x80070005", "ERR_CONN_TIMEOUT", "0x800CCC0E", "E-1042", "403"),
    "app": ("SAP", "Teams", "Excel", "Salesforce", "Zoom", "Jira", "Adobe Acrobat"),
    "team": ("Finance", "HR", "Marketing", "Sales", "Engineering"),
}

URGENT_PHRASES = (
    " This is urgent, I have a client meeting in an hour.",
    " The whole team is affected.",
    " I cannot work at all.",
    " Please help ASAP, payroll is due today.",
)
CALM_PHRASES = ("", "", "", " No rush.", " Whenever possible.")

DEPARTMENTS = ("Finance", "HR", "Sales", "Marketing", "Engineering", "Operations", "Legal")
ROLES_WEIGHTED = (("staff", 0.85), ("manager", 0.12), ("executive", 0.03))


@dataclass
class SyntheticTicket:
    ticket_ref: str
    title: str
    description: str
    category: str
    subcategory: str
    priority: str
    severity: str
    urgency_score: float
    requester_department: str
    requester_role: str
    assignment_group: str
    created_at: datetime
    first_response_at: datetime
    resolved_at: datetime | None
    resolution_minutes: int | None
    response_due_at: datetime
    resolution_due_at: datetime
    sla_breached: bool
    group_open_load: int
    satisfaction: int | None
    is_synthetic: bool = field(default=True)


def _fill(text: str, rng: random.Random) -> str:
    for key, options in SLOTS.items():
        token = "{" + key + "}"
        while token in text:
            text = text.replace(token, rng.choice(options), 1)
    return text


def _weighted(rng: random.Random, items: Iterable[tuple[str, float]]) -> str:
    pairs = list(items)
    return rng.choices([p[0] for p in pairs], weights=[p[1] for p in pairs], k=1)[0]


def _shift_priority(priority: str, steps: int) -> str:
    idx = min(max(PRIORITIES.index(priority) - steps, 0), len(PRIORITIES) - 1)
    return PRIORITIES[idx]


def _arrival_times(
    rng: random.Random, start: datetime, days: int, per_day: float
) -> list[datetime]:
    """Business-hour weighted arrivals, quieter weekends, occasional spike days."""
    times: list[datetime] = []
    for day in range(days):
        date = start + timedelta(days=day)
        weekday = date.weekday()
        factor = 0.25 if weekday >= 5 else (1.25 if weekday == 0 else 1.0)
        if rng.random() < 0.04:  # outage / spike day
            factor *= 2.5
        count = max(0, round(rng.gauss(per_day * factor, (per_day * factor) ** 0.5)))
        for _ in range(count):
            hour = rng.choices(
                range(24), weights=[1] * 7 + [6, 10, 10, 9, 8, 7, 8, 8, 7, 5] + [2] * 7, k=1
            )[0]
            times.append(date + timedelta(hours=hour, minutes=rng.randrange(60)))
    times.sort()
    return times


def generate_tickets(
    count: int | None = None,
    *,
    days: int = 180,
    per_day: float = 45.0,
    seed: int = 42,
    end: datetime | None = None,
) -> list[SyntheticTicket]:
    """Generate synthetic tickets over ``days`` days ending at ``end`` (default: now, UTC).

    ``count`` truncates the output to the most recent ``count`` tickets if given.
    """
    rng = random.Random(seed)  # noqa: S311 - reproducible demo data, not security
    end = (end or datetime.now(UTC)).replace(second=0, microsecond=0)
    start = (end - timedelta(days=days)).replace(hour=0, minute=0)
    arrivals = [t for t in _arrival_times(rng, start, days, per_day) if t <= end]

    # Template mix: access and software issues are the most common in service desks.
    template_weights = [1.6, 0.8, 0.6, 1.2, 1.0, 0.7, 1.1, 0.8, 0.4, 1.5, 0.9, 0.7, 0.25, 0.5]
    open_by_group: dict[str, list[datetime]] = {g: [] for g in ASSIGNMENT_GROUPS.values()}
    tickets: list[SyntheticTicket] = []

    for n, created in enumerate(arrivals):
        tpl = rng.choices(TEMPLATES, weights=template_weights, k=1)[0]
        variant = rng.randrange(len(tpl.titles))
        title = _fill(tpl.titles[variant], rng)
        description = _fill(tpl.descriptions[min(variant, len(tpl.descriptions) - 1)], rng)
        role = _weighted(rng, ROLES_WEIGHTED)

        urgent = rng.random() < 0.18
        description += rng.choice(URGENT_PHRASES) if urgent else rng.choice(CALM_PHRASES)
        priority = rng.choices(PRIORITIES, weights=tpl.priority_weights, k=1)[0]
        if urgent:
            priority = _shift_priority(priority, 1)
        if role == "executive":
            priority = _shift_priority(priority, 1)
        urgency = min(1.0, max(0.0, rng.gauss(0.75 if urgent else 0.3, 0.12)))

        group = ASSIGNMENT_GROUPS[tpl.category]
        # Workload = tickets in this group still open at creation time.
        queue = [t for t in open_by_group[group] if t > created]
        open_by_group[group] = queue
        load = len(queue)

        resp_min, res_min = DEFAULT_SLA_MINUTES[priority]
        priority_speed = {"P1": 0.25, "P2": 0.5, "P3": 1.0, "P4": 1.6}[priority]
        load_factor = 1.0 + 0.04 * load
        median_hours = tpl.base_hours * priority_speed * load_factor
        hours = rng.lognormvariate(0, 0.7) * median_hours
        resolution_minutes = max(5, int(hours * 60))
        response_minutes = max(1, int(rng.lognormvariate(0, 0.6) * resp_min * 0.6 * load_factor))

        resolved = created + timedelta(minutes=resolution_minutes)
        is_resolved = resolved <= end
        queue.append(resolved)

        response_due = created + timedelta(minutes=resp_min)
        resolution_due = created + timedelta(minutes=res_min)
        breached = (resolved if is_resolved else end) > resolution_due

        satisfaction: int | None = None
        if is_resolved and rng.random() < 0.6:
            base = 4.6 - (1.4 if breached else 0.0) - (0.3 if urgent else 0.0)
            satisfaction = int(min(5, max(1, round(rng.gauss(base, 0.7)))))

        tickets.append(
            SyntheticTicket(
                ticket_ref=f"SYN-{n + 1:06d}",
                title=title,
                description=description,
                category=tpl.category,
                subcategory=tpl.subcategory,
                priority=priority,
                severity=tpl.severity,
                urgency_score=round(urgency, 3),
                requester_department=rng.choice(DEPARTMENTS),
                requester_role=role,
                assignment_group=group,
                created_at=created,
                first_response_at=created + timedelta(minutes=response_minutes),
                resolved_at=resolved if is_resolved else None,
                resolution_minutes=resolution_minutes if is_resolved else None,
                response_due_at=response_due,
                resolution_due_at=resolution_due,
                sla_breached=breached,
                group_open_load=load,
                satisfaction=satisfaction,
            )
        )

    return tickets[-count:] if count else tickets


def iter_rows(tickets: Iterable[SyntheticTicket]) -> Iterator[dict[str, object]]:
    for t in tickets:
        row = asdict(t)
        for key, value in row.items():
            if isinstance(value, datetime):
                row[key] = value.isoformat()
        yield row


def write_csv(tickets: list[SyntheticTicket], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = list(iter_rows(tickets))
    with path.open("w", newline="", encoding="utf-8") as fh:
        fh.write("# SYNTHETIC DEMO DATA generated by NexOps AI - not real tickets\n")
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:  # pragma: no cover - thin CLI wrapper
    import argparse

    parser = argparse.ArgumentParser(description="Generate SYNTHETIC NexOps AI ticket data")
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--per-day", type=float, default=45.0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=Path("data/synthetic_tickets.csv"))
    args = parser.parse_args()
    tickets = generate_tickets(days=args.days, per_day=args.per_day, seed=args.seed)
    write_csv(tickets, args.out)
    print(f"Wrote {len(tickets)} SYNTHETIC tickets to {args.out}")


if __name__ == "__main__":  # pragma: no cover
    main()
