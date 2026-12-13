"""Authentication: login, lockout, refresh rotation with reuse detection, logout, passwords,
invitations and sessions. Runs against real Postgres + Redis."""

from __future__ import annotations

import email
import email.policy
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.api.conftest import ADMIN, DEMO_PASSWORD, EMPLOYEE, EMPLOYEE_2, Session, assert_error

pytestmark = pytest.mark.db


def _mailbox_token(kind: str, to: str) -> str:
    import os

    files = sorted(
        Path(os.environ["DEV_MAILBOX_DIR"]).glob("*.eml"), key=lambda p: p.stat().st_mtime
    )
    for path in reversed(files):
        raw = path.read_text()
        msg = email.message_from_string(raw, policy=email.policy.default)
        body = msg.get_content() if not msg.is_multipart() else ""  # type: ignore[attr-defined]
        if msg["To"] == to and kind in body:
            assert "DEV MAILBOX" in raw  # labelled as not sent
            match = re.search(r"token=([A-Za-z0-9_\-]+)", body)
            assert match
            return match.group(1)
    raise AssertionError(f"no {kind} email for {to}")


def test_login_returns_tokens_user_and_httponly_cookie(
    make_client: Callable[[], TestClient],
) -> None:
    client = make_client()
    resp = client.post(
        "/api/v1/auth/login", json={"email": ADMIN.upper(), "password": DEMO_PASSWORD}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == 900
    assert "it_admin" in body["user"]["roles"] and "audit.read" in body["user"]["permissions"]
    cookie = resp.headers["set-cookie"]
    assert (
        "nexops_refresh=" in cookie and "HttpOnly" in cookie and "samesite=strict" in cookie.lower()
    )
    assert "Path=/api/v1/auth" in cookie


def test_wrong_password_and_unknown_email_get_the_same_answer(
    make_client: Callable[[], TestClient],
) -> None:
    client = make_client()
    a = client.post(
        "/api/v1/auth/login", json={"email": EMPLOYEE, "password": "wrong-password-123"}
    )
    b = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@demo.example.com", "password": "wrong-password-123"},
    )
    assert (
        assert_error(a, 401, "invalid_credentials")["message"]
        == assert_error(b, 401, "invalid_credentials")["message"]
    )


def test_account_locks_after_repeated_failures(
    make_client: Callable[[], TestClient], login: Callable[..., Session]
) -> None:
    client = make_client()
    for _ in range(5):
        assert (
            client.post(
                "/api/v1/auth/login", json={"email": EMPLOYEE_2, "password": "bad-password-xyz"}
            ).status_code
            == 401
        )
    locked = client.post(
        "/api/v1/auth/login", json={"email": EMPLOYEE_2, "password": DEMO_PASSWORD}
    )
    assert_error(locked, 423, "account_locked")
    # Unlock for the other tests (normally the lock expires; here we clear it directly).
    from sqlalchemy import update

    from nexops.db.session import get_sessionmaker
    from nexops.modules.identity.infrastructure.models import User

    with get_sessionmaker()() as db:
        db.execute(
            update(User)
            .where(User.email == EMPLOYEE_2)
            .values(locked_until=None, failed_login_count=0)
        )
        db.commit()
    audit = login(ADMIN).get("/audit-logs", params={"action": "auth.account_locked"}).json()
    assert audit["items"], "lockout must be audited"


def test_login_is_rate_limited(make_client: Callable[[], TestClient]) -> None:
    client = make_client()
    codes = [
        client.post(
            "/api/v1/auth/login", json={"email": "x@demo.example.com", "password": "p"}
        ).status_code
        for _ in range(11)
    ]
    assert codes[-1] == 429 and set(codes[:10]) == {401}


def test_refresh_rotates_and_detects_reuse(login: Callable[..., Session]) -> None:
    s = login(EMPLOYEE)
    old_cookie = s.client.cookies.get("nexops_refresh")
    missing_csrf = s.client.post("/api/v1/auth/refresh")
    assert_error(missing_csrf, 401, "csrf_failed")
    rotated = s.client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": s.csrf})
    assert rotated.status_code == 200
    new_token = rotated.json()["access_token"]
    assert s.client.cookies.get("nexops_refresh") != old_cookie
    # The previous access token belongs to the rotated session and stops working.
    assert_error(s.get("/auth/me"), 401, "session_revoked")
    s.token = new_token
    assert s.get("/auth/me").status_code == 200

    # Replaying the old refresh token = theft signal: the whole session family is revoked.
    thief = TestClient(s.client.app)
    thief.cookies.set("nexops_refresh", old_cookie or "", path="/api/v1/auth")
    assert_error(
        thief.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": s.csrf}), 401, "session_revoked"
    )
    assert_error(s.get("/auth/me"), 401, "session_revoked")


def test_logout_revokes_access_token_and_cookie(login: Callable[..., Session]) -> None:
    s = login(EMPLOYEE)
    assert s.post("/auth/logout").status_code == 204
    assert_error(s.get("/auth/me"), 401, "session_revoked")
    assert_error(s.client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": s.csrf}), 401)


def test_profile_update_and_validation(login: Callable[..., Session]) -> None:
    s = login(EMPLOYEE)
    resp = s.patch("/auth/me", json={"job_title": "Senior Accountant", "phone": "+91 90000 00000"})
    assert resp.status_code == 200 and resp.json()["job_title"] == "Senior Accountant"
    assert_error(s.patch("/auth/me", json={"email": "evil@x.com"}), 422, "validation_error")
    assert_error(s.patch("/auth/me", json={"full_name": ""}), 422, "validation_error")


def test_password_change_revokes_other_sessions(login: Callable[..., Session]) -> None:
    from tests.api.conftest import ENGINEER_2

    first, second = login(ENGINEER_2), login(ENGINEER_2)
    weak = first.post(
        "/auth/password/change",
        json={"current_password": DEMO_PASSWORD, "new_password": "password1234"},
    )
    assert_error(weak, 400, "weak_password")
    wrong = first.post(
        "/auth/password/change",
        json={"current_password": "nope-nope-nope", "new_password": "Correct-Horse-42!"},
    )
    assert_error(wrong, 400, "invalid_current_password")
    ok = first.post(
        "/auth/password/change",
        json={"current_password": DEMO_PASSWORD, "new_password": "Correct-Horse-42!"},
    )
    assert ok.status_code == 204
    assert first.get("/auth/me").status_code == 200
    assert_error(second.get("/auth/me"), 401, "session_revoked")
    # restore for other tests
    back = first.post(
        "/auth/password/change",
        json={"current_password": "Correct-Horse-42!", "new_password": DEMO_PASSWORD},
    )
    assert back.status_code == 204


def test_password_reset_flow_uses_labelled_dev_mailbox(
    make_client: Callable[[], TestClient], login: Callable[..., Session]
) -> None:
    from tests.api.conftest import EMPLOYEE_2

    client = make_client()
    unknown = client.post(
        "/api/v1/auth/password-reset/request", json={"email": "ghost@demo.example.com"}
    )
    assert unknown.status_code == 202
    sessions_before = login(EMPLOYEE_2)
    assert (
        client.post("/api/v1/auth/password-reset/request", json={"email": EMPLOYEE_2}).status_code
        == 202
    )
    token = _mailbox_token("reset-password", EMPLOYEE_2)
    bad = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": "x" * 43, "new_password": "Another-Strong-77!"},
    )
    assert_error(bad, 400, "invalid_token")
    ok = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": "Another-Strong-77!"},
    )
    assert ok.status_code == 204
    assert_error(sessions_before.get("/auth/me"), 401, "session_revoked")
    reused = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": "Yet-Another-88!x"},
    )
    assert_error(reused, 400, "invalid_token")
    s = login(EMPLOYEE_2, "Another-Strong-77!")
    assert (
        s.post(
            "/auth/password/change",
            json={"current_password": "Another-Strong-77!", "new_password": DEMO_PASSWORD},
        ).status_code
        == 204
    )


def test_invitation_flow(
    login: Callable[..., Session], make_client: Callable[[], TestClient]
) -> None:
    admin = login(ADMIN)
    email = "new.hire@demo.example.com"
    invited = admin.post(
        "/users/invitations",
        json={"email": email, "full_name": "New Hire", "role_keys": ["employee"]},
        headers={"Idempotency-Key": "invite-new-hire"},
    )
    assert invited.status_code == 201 and invited.json()["status"] == "invited"
    again = admin.post(
        "/users/invitations",
        json={"email": email, "full_name": "New Hire", "role_keys": ["employee"]},
        headers={"Idempotency-Key": "invite-new-hire"},
    )
    assert again.status_code == 201 and again.json()["id"] == invited.json()["id"]
    dup = admin.post(
        "/users/invitations", json={"email": email, "full_name": "Dup", "role_keys": ["employee"]}
    )
    assert_error(dup, 409, "email_taken")
    # invited users cannot sign in yet
    client = make_client()
    assert_error(
        client.post("/api/v1/auth/login", json={"email": email, "password": "whatever-123456"}), 401
    )
    token = _mailbox_token("accept-invite", email)
    accepted = client.post(
        "/api/v1/auth/invitations/accept",
        json={"token": token, "full_name": "New Hire", "password": "Welcome-To-NexOps-1"},
    )
    assert accepted.status_code == 200 and accepted.json()["user"]["status"] == "active"
    assert_error(
        client.post(
            "/api/v1/auth/invitations/accept",
            json={"token": token, "full_name": "X", "password": "Welcome-To-NexOps-2"},
        ),
        400,
        "invalid_token",
    )


def test_sessions_list_and_revoke(login: Callable[..., Session]) -> None:
    a, b = login(EMPLOYEE), login(EMPLOYEE)
    sessions = a.get("/auth/sessions").json()
    assert sum(1 for s in sessions if s["current"]) == 1 and len(sessions) >= 2
    other = next(s for s in b.get("/auth/sessions").json() if s["current"])
    assert a.delete(f"/auth/sessions/{other['id']}").status_code == 204
    assert_error(b.get("/auth/me"), 401, "session_revoked")
    assert_error(a.delete(f"/auth/sessions/{other['id']}"), 404, "not_found")


def test_tampered_or_missing_token_is_rejected(
    make_client: Callable[[], TestClient], login: Callable[..., Session]
) -> None:
    client = make_client()
    assert_error(client.get("/api/v1/auth/me"), 401, "unauthorized")
    s = login(EMPLOYEE)
    head, payload, sig = s.token.split(".")
    forged = f"{head}.{payload}.{sig[:-2]}xx"
    assert_error(
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}"}),
        401,
        "token_invalid",
    )
