"""Injection payloads, mass assignment and input limits over HTTP, against real PostgreSQL."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import func, select

from tests.api.conftest import ADMIN, EMPLOYEE, ENGINEER, Session, assert_error

pytestmark = pytest.mark.db

SQLI = [
    "' OR '1'='1",
    "'; DROP TABLE tickets; --",
    "1) UNION SELECT password_hash FROM users --",
    "%' AND pg_sleep(3) --",
    "\\'; SELECT 1; --",
    "\x00",
]
XSS = '<img src=x onerror="alert(1)"><script>alert(document.cookie)</script>'


def _count_tickets() -> int:
    from nexops.db.session import get_sessionmaker
    from nexops.modules.tickets.infrastructure.models import Ticket

    with get_sessionmaker()() as db:
        return int(db.scalar(select(func.count()).select_from(Ticket)) or 0)


@pytest.mark.parametrize("payload", SQLI)
def test_sql_injection_in_search_filters_and_sort_is_inert(
    login: Callable[..., Session], payload: str
) -> None:
    eng = login(ENGINEER)
    before = _count_tickets()
    for params in (
        {"q": payload},
        {"status": payload},
        {"priority": payload},
        {"sort": payload},
        {"cursor": payload},
        {"category_id": payload},
        {"assignee_id": payload},
    ):
        resp = eng.get("/tickets", params=params)
        # 400 = the cursor is refused as invalid; never a 500 or a database error.
        assert resp.status_code in (200, 400, 422), (params, resp.status_code, resp.text)
    for path, params in (
        ("/audit-logs", {"action": payload}),
        ("/users", {"q": payload}),
        ("/kb/articles", {"q": payload}),
    ):
        resp = (
            login(ADMIN).get(path, params=params)
            if path != "/kb/articles"
            else eng.get(path, params=params)
        )
        assert resp.status_code in (200, 422), (path, resp.text)
    assert eng.post("/kb/search", json={"query": payload or "x"}).status_code in (200, 422)
    assert _count_tickets() == before


def test_nul_bytes_in_bodies_are_refused_cleanly(login: Callable[..., Session]) -> None:
    emp = login(EMPLOYEE)
    resp = emp.post("/tickets", json={"title": "NUL probe", "description": "bad \x00 byte here"})
    assert_error(resp, 422, "validation_error")
    assert emp.get("/auth/me").status_code == 200  # the connection pool is still healthy


def test_or_true_search_does_not_leak_other_users_tickets(login: Callable[..., Session]) -> None:
    emp = login(EMPLOYEE)
    resp = emp.get("/tickets", params={"q": "' OR '1'='1", "limit": 100})
    assert resp.status_code == 200
    assert all(t["requester"]["id"] == emp.user["id"] for t in resp.json()["items"])


def test_stored_xss_payload_is_kept_as_plain_data(login: Callable[..., Session]) -> None:
    emp, eng = login(EMPLOYEE), login(ENGINEER)
    t = emp.post("/tickets", json={"title": XSS[:150], "description": XSS}).json()
    eng.post(f"/tickets/{t['id']}/comments", json={"body": XSS})
    detail = eng.get(f"/tickets/{t['id']}")
    # JSON API: stored verbatim, served as application/json with nosniff, never as HTML.
    assert detail.headers["content-type"].startswith("application/json")
    assert detail.headers["x-content-type-options"] == "nosniff"
    assert detail.json()["description"] == XSS


def test_mass_assignment_is_refused(login: Callable[..., Session]) -> None:
    emp, admin = login(EMPLOYEE), login(ADMIN)
    base = {"title": "Mass assignment probe", "description": "Trying extra fields."}
    for extra in (
        {"requester_id": admin.user["id"]},
        {"tenant_id": "00000000-0000-0000-0000-000000000000"},
        {"status": "resolved"},
        {"assignee_id": admin.user["id"]},
        {"sla_risk_score": 0.0},
    ):
        assert_error(emp.post("/tickets", json={**base, **extra}), 422, "validation_error")
    for extra in ({"roles": ["it_admin"]}, {"status": "active"}, {"email": "x@demo.example.com"}):
        resp = emp.patch("/auth/me", json=extra)
        assert resp.status_code == 422, (extra, resp.text)
    me = emp.get("/auth/me").json()
    assert "user.manage" not in me["permissions"]


@pytest.mark.parametrize(
    "body",
    [
        {"title": "", "description": "x"},
        {"title": "a" * 10_000, "description": "x"},
        {"title": "ok title", "description": "d" * 200_000},
        {"title": ["not", "a", "string"], "description": "x"},
        {"title": "ok title", "description": "x", "priority": "P0"},
    ],
)
def test_ticket_input_limits(login: Callable[..., Session], body: dict[str, Any]) -> None:
    resp = login(EMPLOYEE).post("/tickets", json=body)
    assert resp.status_code in (413, 422), resp.text


def test_malformed_json_and_wrong_types_get_clean_errors(login: Callable[..., Session]) -> None:
    emp = login(EMPLOYEE)
    resp = emp.client.post(
        "/api/v1/tickets",
        content=b'{"title": "x", "description":',
        headers={**emp.headers, "Content-Type": "application/json"},
    )
    assert_error(resp, 422, "validation_error")
    assert_error(emp.get("/tickets/not-a-uuid"), 422)
    assert "Traceback" not in resp.text and "sqlalchemy" not in resp.text.lower()


def test_request_id_header_cannot_inject_log_lines(login: Callable[..., Session]) -> None:
    emp = login(EMPLOYEE)
    resp = emp.client.get(
        "/api/v1/auth/me", headers={**emp.headers, "X-Request-ID": "abc\nFAKE log line"}
    )
    assert resp.status_code == 200
    assert "\n" not in resp.headers["X-Request-ID"] and "FAKE" not in resp.headers["X-Request-ID"]


def test_user_enumeration_is_not_possible(login: Callable[..., Session]) -> None:
    client = login(EMPLOYEE).client
    known = client.post("/api/v1/auth/password-reset/request", json={"email": EMPLOYEE})
    unknown = client.post(
        "/api/v1/auth/password-reset/request", json={"email": "nobody@demo.example.com"}
    )
    assert known.status_code == unknown.status_code
    assert known.content == unknown.content


ZAP_PAYLOADS = [
    "thishouldnotexistandhopefullyitwillnot Zaproxy alias impedit expedita quisquam pariatur "
    "exercitationem. Nemo rerum eveniet dolores rem quia dignissimos.",
    "John Doe UNION ALL select NULL -- " + "lorem ipsum dolor sit amet " * 12,
    "\"case when cast(pg_sleep(15.0) as varchar) > '",
    "../" * 16 + " web.xml WEB-INF\\web.xml",
    "a:b & c | !d <-> 'e' (f) " * 20,
    "\\",
]


@pytest.mark.parametrize("text", ZAP_PAYLOADS)
def test_long_or_odd_text_never_breaks_full_text_search(
    login: Callable[..., Session], text: str
) -> None:
    """Found by the Day 6 ZAP scan: similar-ticket search cut its tsquery at 200 characters and
    answered 500 for any long description."""
    eng = login(ENGINEER)
    resp = eng.post("/kb/search", json={"query": text[:500]})
    assert resp.status_code in (200, 422), resp.text  # 422: shorter than the 2-character minimum
    assert eng.get("/tickets", params={"q": text[:200]}).status_code == 200


@pytest.mark.parametrize("text", ZAP_PAYLOADS)
def test_classify_preview_with_long_text_and_duplicates(
    login: Callable[..., Session], hostile: Any, text: str
) -> None:
    eng = login(ENGINEER)
    resp = eng.post(
        "/ai/tickets/classify",
        json={"title": "Long text probe", "description": (text * 3)[:5000] or "xxxxx"},
    )
    assert resp.status_code in (200, 422), resp.text
    if resp.status_code == 200:
        assert isinstance(resp.json()["duplicates"], list)
