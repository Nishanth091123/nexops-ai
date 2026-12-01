"""Tests for the synthetic data generator: deterministic, valid, labelled, and with real signal."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

from nexops.modules.tickets.domain.constants import Priority, Severity
from nexops.synthetic.generator import (
    ASSIGNMENT_GROUPS,
    DEFAULT_SLA_MINUTES,
    TEMPLATES,
    generate_tickets,
    write_csv,
)

END = datetime(2026, 11, 30, 18, 0, tzinfo=UTC)


def _sample() -> list:
    return generate_tickets(days=120, per_day=40, seed=7, end=END)


def test_same_seed_gives_identical_data() -> None:
    assert generate_tickets(days=30, seed=1, end=END) == generate_tickets(days=30, seed=1, end=END)
    assert generate_tickets(days=30, seed=1, end=END) != generate_tickets(days=30, seed=2, end=END)


def test_every_record_is_labelled_synthetic_and_valid() -> None:
    tickets = _sample()
    assert len(tickets) > 2000
    valid_priorities = {p.value for p in Priority}
    valid_severities = {s.value for s in Severity}
    valid_pairs = {(t.category, t.subcategory) for t in TEMPLATES}
    for t in tickets:
        assert t.is_synthetic is True
        assert t.ticket_ref.startswith("SYN-")
        assert t.priority in valid_priorities
        assert t.severity in valid_severities
        assert (t.category, t.subcategory) in valid_pairs
        assert t.assignment_group == ASSIGNMENT_GROUPS[t.category]
        assert "{" not in t.title + t.description, "unfilled template slot"
        assert 0.0 <= t.urgency_score <= 1.0
        assert t.created_at <= END
        assert t.first_response_at > t.created_at
        assert t.satisfaction is None or 1 <= t.satisfaction <= 5


def test_sla_fields_are_derived_consistently() -> None:
    for t in _sample():
        _, resolution_minutes = DEFAULT_SLA_MINUTES[t.priority]
        assert (t.resolution_due_at - t.created_at).total_seconds() == resolution_minutes * 60
        if t.resolved_at is not None:
            assert t.sla_breached == (t.resolved_at > t.resolution_due_at)
            assert t.resolution_minutes is not None
        else:
            assert t.resolution_minutes is None


def test_data_has_learnable_signal() -> None:
    tickets = _sample()
    # Urgent wording correlates with higher urgency scores and higher priority.
    urgent = [t for t in tickets if t.urgency_score > 0.6]
    calm = [t for t in tickets if t.urgency_score < 0.4]
    share_p1p2 = lambda ts: sum(t.priority in {"P1", "P2"} for t in ts) / len(ts)  # noqa: E731
    assert share_p1p2(urgent) > share_p1p2(calm) + 0.1
    # Heavier queues lead to longer resolution times (workload signal for SLA models).
    resolved = [t for t in tickets if t.resolution_minutes is not None and t.priority == "P3"]
    busy = [t.resolution_minutes for t in resolved if t.group_open_load >= 8]
    quiet = [t.resolution_minutes for t in resolved if t.group_open_load <= 2]
    assert busy and quiet
    assert median(busy) > median(quiet)
    # Weekdays are busier than weekends.
    by_weekday = Counter(t.created_at.weekday() for t in tickets)
    assert min(by_weekday[d] for d in range(5)) > max(by_weekday[5], by_weekday[6])


def test_csv_output_carries_synthetic_banner(tmp_path: Path) -> None:
    out = tmp_path / "tickets.csv"
    write_csv(generate_tickets(days=5, seed=3, end=END), out)
    first_line = out.read_text(encoding="utf-8").splitlines()[0]
    assert "SYNTHETIC" in first_line
