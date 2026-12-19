"""Rate limits, body-size limits, response headers, production config and upload abuse."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.api.conftest import EMPLOYEE, ENGINEER, Session, _clear_caches, assert_error

pytestmark = pytest.mark.db


@pytest.fixture
def strict_limits(monkeypatch: pytest.MonkeyPatch, api_database: str) -> Iterator[TestClient]:
    from nexops.main import create_app

    monkeypatch.setenv("API_RATE_PER_MINUTE_IP", "8")
    monkeypatch.setenv("API_RATE_PER_MINUTE_USER", "5")
    _clear_caches()
    yield TestClient(create_app(), client=("198.51.100.20", 40000))
    monkeypatch.undo()
    _clear_caches()


def test_general_per_ip_limit_and_health_is_exempt(strict_limits: TestClient) -> None:
    codes = [strict_limits.get("/api/v1/ai/status").status_code for _ in range(10)]
    assert codes[:8] == [401] * 8 and codes[8:] == [429, 429]
    limited = strict_limits.get("/api/v1/auth/me")
    err = assert_error(limited, 429, "rate_limited")
    assert int(limited.headers["Retry-After"]) >= 1 and err["message"]
    assert limited.headers["X-Content-Type-Options"] == "nosniff"
    assert strict_limits.get("/api/v1/health").status_code == 200  # probes never limited
    other_ip = TestClient(strict_limits.app, client=("198.51.100.21", 40000))
    assert other_ip.get("/api/v1/ai/status").status_code == 401  # limits are per client IP


def test_general_per_user_limit(monkeypatch: pytest.MonkeyPatch, strict_limits: TestClient) -> None:
    monkeypatch.setenv("API_RATE_PER_MINUTE_IP", "100")
    _clear_caches()
    s = Session(strict_limits, EMPLOYEE)
    codes = [s.get("/auth/me").status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and codes[5:] == [429, 429]


def test_oversized_bodies_are_refused_before_parsing(login: Callable[..., Session]) -> None:
    s = login(EMPLOYEE)
    big = '{"title": "x", "description": "' + "a" * (300 * 1024) + '"}'
    resp = s.client.post(
        "/api/v1/tickets", content=big, headers={**s.headers, "Content-Type": "application/json"}
    )
    assert_error(resp, 413, "payload_too_large")

    def chunks() -> Iterator[bytes]:  # no Content-Length: counted while streaming
        yield b'{"title": "x", "description": "'
        for _ in range(40):
            yield b"a" * 10_000
        yield b'"}'

    streamed = s.client.post(
        "/api/v1/tickets",
        content=chunks(),
        headers={**s.headers, "Content-Type": "application/json"},
    )
    assert streamed.status_code == 413
    bogus = s.client.post(
        "/api/v1/auth/login",
        content=b"{}",
        headers={"Content-Type": "application/json", "Content-Length": "abc"},
    )
    assert bogus.status_code in (400, 413)


def test_api_responses_carry_security_headers(login: Callable[..., Session]) -> None:
    s = login(EMPLOYEE)
    resp = s.get("/auth/me")
    h = resp.headers
    assert h["Cache-Control"] == "no-store"
    assert h["X-Frame-Options"] == "DENY" and h["X-Content-Type-Options"] == "nosniff"
    assert h["Referrer-Policy"] == "no-referrer"
    assert "default-src 'none'" in h["Content-Security-Policy"]
    assert "server" not in {k.lower() for k in h} or "uvicorn" not in h.get("server", "")
    # CORS only reflects configured origins.
    evil = s.client.options(
        "/api/v1/auth/me",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"},
    )
    assert evil.headers.get("access-control-allow-origin") != "https://evil.example.com"


def test_production_settings_are_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexops.core.config import Environment, Settings

    weak = Settings(
        environment=Environment.PRODUCTION,
        cors_origins=["*"],
        cookie_secure=False,
        frontend_url="http://app.example.com",
    )
    problems = " ".join(weak.validate_for_production())
    for word in ("JWT_SECRET", "DATABASE_URL", "CORS_ORIGINS", "COOKIE_SECURE", "FRONTEND_URL"):
        assert word in problems
    assert weak.docs_enabled is False
    good = Settings(
        environment=Environment.PRODUCTION,
        jwt_secret="x" * 48,
        database_url="postgresql://u:p@db.example.com/nexops",
        cors_origins=["https://app.example.com"],
        frontend_url="https://app.example.com",
    )
    assert good.validate_for_production() == []
    assert good.refresh_cookie_secure is True


# ------------------------------------------------------------------ uploads


def _ticket(s: Session) -> dict[str, Any]:
    resp = s.post("/tickets", json={"title": "Upload probe", "description": "Testing uploads."})
    return resp.json()  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    ("name", "data", "ctype"),
    [
        ("invoice.pdf", b"MZ\x90\x00" + b"\x00" * 64, "application/pdf"),  # Windows exe as PDF
        ("page.html", b"<html><script>alert(1)</script></html>", "text/html"),
        (
            "logo.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
            "image/svg+xml",
        ),
        ("run.sh", b"#!/bin/sh\nrm -rf /\n", "text/plain"),
        ("report.pdf.exe", b"%PDF-1.4\n", "application/pdf"),
        ("x.png", b"\x7fELF\x02\x01\x01" + b"\x00" * 32, "image/png"),  # Linux binary as PNG
    ],
)
def test_dangerous_uploads_are_refused(
    login: Callable[..., Session], name: str, data: bytes, ctype: str
) -> None:
    s = login(EMPLOYEE)
    t = _ticket(s)
    resp = s.post(f"/tickets/{t['id']}/attachments", files={"file": (name, data, ctype)})
    assert resp.status_code == 415, (name, resp.status_code, resp.text)


def test_zip_that_is_not_an_office_document_is_refused(login: Callable[..., Session]) -> None:
    s = login(EMPLOYEE)
    t = _ticket(s)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("payload/evil.exe", b"MZ")
    resp = s.post(
        f"/tickets/{t['id']}/attachments",
        files={"file": ("report.docx", buf.getvalue(), "application/octet-stream")},
    )
    assert resp.status_code == 415


def test_path_traversal_and_header_injection_in_filenames(login: Callable[..., Session]) -> None:
    s, eng = login(EMPLOYEE), login(ENGINEER)
    t = _ticket(s)
    resp = s.post(
        f"/tickets/{t['id']}/attachments",
        files={"file": ('../../etc/pass"wd\r\nX-Evil: 1.txt', b"just text", "text/plain")},
    )
    assert resp.status_code == 201, resp.text
    att = resp.json()
    assert "/" not in att["filename"] and ".." not in att["filename"]
    assert "\r" not in att["filename"] and "\n" not in att["filename"]
    dl = eng.get(f"/tickets/{t['id']}/attachments/{att['id']}")
    assert dl.status_code == 200 and "x-evil" not in {k.lower() for k in dl.headers}
    assert dl.headers["content-disposition"].startswith("attachment")
    assert dl.headers["x-content-type-options"] == "nosniff"


def test_kb_upload_refuses_executables(login: Callable[..., Session]) -> None:
    from tests.api.conftest import ADMIN

    admin = login(ADMIN)
    resp = admin.post(
        "/kb/documents",
        files={"file": ("guide.pdf", b"MZ\x90\x00" + b"\x00" * 64, "application/pdf")},
        data={"title": "Bad guide", "visibility": "internal"},
    )
    assert resp.status_code in (415, 422), resp.text


def test_every_json_request_body_rejects_unknown_fields() -> None:
    from nexops.main import create_app

    spec = create_app().openapi()
    schemas = spec["components"]["schemas"]
    loose = []
    for path, item in spec["paths"].items():
        for method, op in item.items():
            content = op.get("requestBody", {}).get("content", {})
            ref = content.get("application/json", {}).get("schema", {}).get("$ref")
            if ref and schemas[ref.rsplit("/", 1)[1]].get("additionalProperties") is not False:
                loose.append(f"{method.upper()} {path}")
    assert loose == []


def test_open_notification_streams_do_not_hold_database_connections(
    login: Callable[..., Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by the Day 6 browser suite: each open tab's SSE stream kept a pooled connection,
    so ~15 tabs exhausted the pool and every other request timed out."""
    from nexops.db.session import get_engine
    from nexops.modules.notifications.api import routes

    monkeypatch.setattr(routes, "HEARTBEAT_SECONDS", 0.2)
    s = login(EMPLOYEE)
    pool = get_engine().pool
    with s.client.stream("GET", "/api/v1/notifications/stream", headers=s.headers) as resp:
        assert resp.status_code == 200
        first = next(resp.iter_lines())
        assert first.startswith("event: ready")
        assert pool.checkedout() == 0  # type: ignore[attr-defined]
        assert s.get("/auth/me").status_code == 200


def test_spoofed_x_forwarded_for_cannot_dodge_rate_limits(
    monkeypatch: pytest.MonkeyPatch, api_database: str
) -> None:
    from nexops.main import create_app

    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("API_RATE_PER_MINUTE_IP", "3")
    _clear_caches()
    try:
        client = TestClient(create_app(), client=("10.0.0.5", 40000))
        codes = []
        for i in range(5):
            # The attacker invents a new "client IP" each time; nginx appends the real one.
            spoofed = f"198.51.100.{i}, 203.0.113.50"
            codes.append(
                client.get("/api/v1/ai/status", headers={"X-Forwarded-For": spoofed}).status_code
            )
        assert codes == [401, 401, 401, 429, 429]
    finally:
        monkeypatch.undo()
        _clear_caches()
