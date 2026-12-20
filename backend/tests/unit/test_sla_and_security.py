"""Pure unit tests: SLA rules, password policy, tokens, CSV escaping and upload type detection."""

from __future__ import annotations

import io
import uuid
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from nexops.core.config import Settings
from nexops.core.errors import PayloadTooLarge, UnsupportedMediaType
from nexops.core.security import (
    AccessClaims,
    create_access_token,
    csrf_matches,
    csrf_token_for,
    decode_access_token,
    hash_password,
    password_problems,
    verify_password,
)
from nexops.core.storage import LocalStorage, safe_filename
from nexops.modules.analytics.api.routes import csv_safe
from nexops.modules.tickets.domain.constants import TicketStatus, can_transition
from nexops.modules.tickets.domain.sla import due_times, format_number, parse_number, sla_state

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


@dataclass
class T:
    status: str = "in_progress"
    created_at: datetime = NOW - timedelta(hours=10)
    resolution_due_at: datetime | None = NOW + timedelta(hours=10)
    resolved_at: datetime | None = None
    closed_at: datetime | None = None
    sla_paused_since: datetime | None = None


@pytest.mark.parametrize(
    ("ticket", "expected"),
    [
        (T(), "ok"),
        (T(resolution_due_at=NOW + timedelta(hours=3)), "at_risk"),  # 3h of 13h left (< 25%)
        (T(resolution_due_at=NOW - timedelta(minutes=1)), "breached"),
        (T(sla_paused_since=NOW - timedelta(hours=1)), "paused"),
        (T(resolution_due_at=None), "ok"),
        (
            T(status="resolved", resolved_at=NOW, resolution_due_at=NOW + timedelta(seconds=1)),
            "met",
        ),
        (
            T(status="resolved", resolved_at=NOW, resolution_due_at=NOW - timedelta(seconds=1)),
            "breached",
        ),
        (T(status="closed", closed_at=NOW, resolution_due_at=NOW - timedelta(hours=1)), "breached"),
    ],
)
def test_sla_state(ticket: T, expected: str) -> None:
    assert sla_state(ticket, NOW) == expected


def test_due_times_shift_by_paused_time() -> None:
    response, resolution = due_times(NOW, 60, 480, paused_seconds=1800)
    assert response == NOW + timedelta(minutes=90) and resolution == NOW + timedelta(minutes=510)


def test_ticket_numbers() -> None:
    assert format_number(1042) == "PD-001042"
    assert (
        parse_number("nx-001042") == 1042
        and parse_number("pd-001042") == 1042
        and parse_number("#77") == 77
        and parse_number("laptop") is None
    )


def test_status_transitions() -> None:
    assert can_transition(TicketStatus.NEW, TicketStatus.ESCALATED)
    assert can_transition(TicketStatus.RESOLVED, TicketStatus.IN_PROGRESS)
    assert not can_transition(TicketStatus.CLOSED, TicketStatus.IN_PROGRESS)
    assert not can_transition(TicketStatus.NEW, TicketStatus.WAITING_ON_USER)


def test_password_hashing_and_policy() -> None:
    hashed = hash_password("Correct-Horse-42!")
    assert hashed.startswith("$argon2id$") and verify_password("Correct-Horse-42!", hashed)
    assert not verify_password("wrong", hashed) and not verify_password("x", None)
    assert password_problems("Correct-Horse-42!") == []
    assert password_problems("short")
    assert password_problems("password1234")  # common
    assert password_problems("aaaaaaaaaaaaaa")  # too simple
    assert password_problems("karthik-secure-77", email="karthik@x.com")


def test_access_token_round_trip_and_tampering() -> None:
    settings = Settings(jwt_secret="x" * 40)  # type: ignore[arg-type]
    claims = AccessClaims(uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
    token, ttl = create_access_token(claims, settings)
    assert ttl == 900 and decode_access_token(token, settings) == claims
    assert decode_access_token(token, Settings(jwt_secret="y" * 40)) is None  # type: ignore[arg-type]
    assert decode_access_token(token[:-3] + "abc", settings) is None


def test_csrf_token_is_bound_to_session_family() -> None:
    settings = Settings(jwt_secret="x" * 40)  # type: ignore[arg-type]
    family = uuid.uuid4()
    token = csrf_token_for(family, settings)
    assert csrf_matches(token, family, settings)
    assert not csrf_matches(token, uuid.uuid4(), settings) and not csrf_matches(
        None, family, settings
    )


@pytest.mark.parametrize("value", ["=1+1", "+SUM(A1)", "-2", "@cmd", "\tx"])
def test_csv_injection_is_neutralised(value: str) -> None:
    assert csv_safe(value).startswith("'")


def test_csv_plain_values_unchanged() -> None:
    assert csv_safe("Laptop slow") == "Laptop slow" and csv_safe(None) == ""


def test_upload_detection(tmp_path: object) -> None:
    storage = LocalStorage(Settings(storage_dir=str(tmp_path), max_upload_mb=1))
    png = storage.save(io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 10), "a.PNG", prefix="t")
    assert png.content_type == "image/png" and len(png.sha256) == 64 and png.filename == "a.PNG"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/workbook.xml", "<x/>")
    assert storage.save(io.BytesIO(buf.getvalue()), "s.xlsx", prefix="t").content_type.endswith(
        "spreadsheetml.sheet"
    )
    with pytest.raises(UnsupportedMediaType):
        storage.save(
            io.BytesIO(b"%PDF-1.7"), "invoice.docx", prefix="t"
        )  # extension/content mismatch
    with pytest.raises(UnsupportedMediaType):
        storage.save(io.BytesIO(b"\x00\x01binary"), "x.txt", prefix="t")
    with pytest.raises(PayloadTooLarge):
        storage.save(io.BytesIO(b"a" * (1024 * 1024 + 1)), "big.txt", prefix="t")
    with pytest.raises(ValueError, match="escapes"):
        storage.path_for("../../etc/passwd")


def test_safe_filename() -> None:
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename('C:\\temp\\bad"name.txt') == "bad_name.txt"
    assert safe_filename(None) == "file"
