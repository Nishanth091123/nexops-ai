"""Token forgery, expiry, CSRF on refresh and cookie attributes."""

from __future__ import annotations

import base64
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient

from tests.api.conftest import EMPLOYEE, Session, assert_error

pytestmark = pytest.mark.db


def _b64(data: dict[str, object]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def _claims(s: Session) -> dict[str, object]:
    claims: dict[str, object] = jwt.decode(s.token, options={"verify_signature": False})
    return claims


def _call(s: Session, token: str) -> int:
    return int(
        s.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code
    )


def test_forged_tokens_are_rejected(login: Callable[..., Session]) -> None:
    s = login(EMPLOYEE)
    claims = _claims(s)
    alg_none = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64(claims)}."
    other_key = jwt.encode(claims, "attacker-chosen-secret-attacker-chosen", algorithm="HS256")
    expired = jwt.encode(
        {**claims, "exp": datetime.now(UTC) - timedelta(minutes=1)},
        "dev-only-change-me-dev-only-change-me",
        algorithm="HS256",
    )
    payload, sig = s.token.rsplit(".", 1)[0], s.token.rsplit(".", 1)[1]
    head, body = payload.split(".")
    elevated = json.loads(base64.urlsafe_b64decode(body + "==="))
    elevated["sub"] = str(uuid.uuid4())
    tampered = f"{head}.{_b64(elevated)}.{sig}"
    for token in (alg_none, other_key, expired, tampered, "garbage", s.token + "x"):
        assert _call(s, token) == 401, token[:40]
    assert _call(s, s.token) == 200


def test_access_token_for_another_session_or_issuer_is_rejected(
    login: Callable[..., Session],
) -> None:
    from nexops.core.config import get_settings

    s = login(EMPLOYEE)
    claims = _claims(s)
    secret = get_settings().jwt_secret.get_secret_value()
    wrong_session = jwt.encode({**claims, "sid": str(uuid.uuid4())}, secret, algorithm="HS256")
    wrong_issuer = jwt.encode({**claims, "iss": "someone-else"}, secret, algorithm="HS256")
    missing_tenant = jwt.encode(
        {k: v for k, v in claims.items() if k != "tid"}, secret, algorithm="HS256"
    )
    for token in (wrong_session, wrong_issuer, missing_tenant):
        assert _call(s, token) == 401


def test_refresh_needs_the_matching_csrf_token(
    login: Callable[..., Session], make_client: Callable[[], TestClient]
) -> None:
    a, b = login(EMPLOYEE), login(EMPLOYEE)
    assert_error(a.client.post("/api/v1/auth/refresh"), 401, "csrf_failed")
    # B's CSRF token is bound to B's session family, so it cannot refresh A's session.
    assert_error(
        a.client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": b.csrf}), 401, "csrf_failed"
    )
    ok = a.client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": a.csrf})
    assert ok.status_code == 200
    # Without the cookie (another browser) the CSRF token alone is useless.
    stranger = make_client()
    resp = stranger.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": a.csrf})
    assert resp.status_code == 401


def test_refresh_cookie_attributes(make_client: Callable[[], TestClient]) -> None:
    client = make_client()
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": EMPLOYEE, "password": "NexOps-Demo#2026"},
    )
    cookie = resp.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/v1/auth" in cookie
    # The refresh token lives only in the HttpOnly cookie, never in JavaScript-readable JSON.
    body = resp.json()
    assert "access_token" in body and "refresh_token" not in body
    refresh_value = cookie.split("=", 1)[1].split(";", 1)[0]
    assert refresh_value and refresh_value not in json.dumps(body).lower()


def test_disabled_user_loses_access_immediately(login: Callable[..., Session]) -> None:
    from sqlalchemy import update

    from nexops.db.session import get_sessionmaker
    from nexops.modules.identity.infrastructure.models import User

    s = login("lakshmi.narayanan@demo.example.com")
    with get_sessionmaker()() as db:
        db.execute(update(User).where(User.id == uuid.UUID(s.user["id"])).values(status="disabled"))
        db.commit()
    try:
        assert _call(s, s.token) == 401
    finally:
        with get_sessionmaker()() as db:
            db.execute(
                update(User).where(User.id == uuid.UUID(s.user["id"])).values(status="active")
            )
            db.commit()
