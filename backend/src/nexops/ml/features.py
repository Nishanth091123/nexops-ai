"""Feature definitions shared by training and serving, so both always compute the same inputs.

SLA-breach model: one row describes an OPEN ticket at a moment in time ("snapshot"). Training
builds snapshots from synthetic history; serving builds them from live open tickets. Only data
known at that moment is used (no resolution time, no future workload).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

SLA_CATEGORICAL = ("priority", "severity", "category", "subcategory")
SLA_NUMERIC = (
    "group_open_load",
    "elapsed_fraction",
    "hours_remaining",
    "responded",
    "text_length",
)
SLA_COLUMNS = SLA_CATEGORICAL + SLA_NUMERIC

FEATURE_LABELS = {
    "priority": "Priority",
    "severity": "Severity",
    "category": "Category",
    "subcategory": "Subcategory",
    "group_open_load": "Open tickets in the group",
    "elapsed_fraction": "Share of SLA time used",
    "hours_remaining": "Hours left to the deadline",
    "responded": "First response given",
    "text_length": "Description length",
}


@dataclass
class SlaSnapshot:
    priority: str
    severity: str
    category: str
    subcategory: str
    group_open_load: int
    created_at: datetime
    resolution_due_at: datetime
    at: datetime
    responded: bool
    text_length: int

    def row(self) -> dict[str, Any]:
        window = max((self.resolution_due_at - self.created_at).total_seconds(), 60.0)
        elapsed = (self.at - self.created_at).total_seconds()
        return {
            "priority": self.priority,
            "severity": self.severity,
            "category": self.category or "Uncategorised",
            "subcategory": self.subcategory or "None",
            "group_open_load": float(self.group_open_load),
            "elapsed_fraction": round(min(max(elapsed / window, 0.0), 1.5), 4),
            "hours_remaining": round((self.resolution_due_at - self.at).total_seconds() / 3600, 3),
            "responded": 1.0 if self.responded else 0.0,
            "text_length": float(min(self.text_length, 4000)),
        }


def classifier_text(title: str, description: str) -> str:
    return f"{title}\n{description}".strip().lower()


def readable(feature: str, value: Any) -> str:
    """Human text for a contribution, e.g. "Priority = P1" or "Open tickets in the group: 14"."""
    label = FEATURE_LABELS.get(feature, feature)
    if feature in SLA_CATEGORICAL:
        return f"{label} = {value}"
    if feature == "elapsed_fraction":
        return f"{label}: {round(float(value) * 100)}%"
    if feature == "responded":
        return f"{label}: {'yes' if value else 'no'}"
    if feature == "hours_remaining":
        return f"{label}: {float(value):.1f}"
    return f"{label}: {int(value)}"
