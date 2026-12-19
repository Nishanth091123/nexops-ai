"""Object-level authorization: one user can never reach another user's or tenant's records."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.api.conftest import (
    ADMIN,
    EMPLOYEE,
    EMPLOYEE_2,
    ENGINEER,
    ENGINEER_2,
    Session,
    assert_error,
)

pytestmark = pytest.mark.db
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _db() -> Any:
    from nexops.db.session import get_sessionmaker

    return get_sessionmaker()()


def _ticket(s: Session, title: str = "IDOR probe: laptop will not boot") -> dict[str, Any]:
    resp = s.post("/tickets", json={"title": title, "description": "Black screen after logo."})
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


def test_employee_cannot_touch_another_employees_ticket(login: Callable[..., Session]) -> None:
    owner, other = login(EMPLOYEE), login(EMPLOYEE_2)
    t = _ticket(owner)
    att = owner.post(
        f"/tickets/{t['id']}/attachments", files={"file": ("s.png", PNG, "image/png")}
    ).json()
    tid = t["id"]
    probes = [
        other.get(f"/tickets/{tid}"),
        other.get(f"/tickets/{tid}/history"),
        other.get(f"/tickets/{tid}/attachments/{att['id']}"),
        other.post(f"/tickets/{tid}/comments", json={"body": "hello"}),
        other.post(f"/tickets/{tid}/attachments", files={"file": ("s.png", PNG, "image/png")}),
        other.post(f"/tickets/{tid}/escalate", json={"reason": "please hurry up"}),
        other.post(f"/tickets/{tid}/reopen", json={"reason": "still broken"}),
        other.put(f"/tickets/{tid}/rating", json={"score": 1}),
    ]
    for resp in probes:
        assert resp.status_code in (403, 404), (resp.request.method, resp.request.url, resp.text)
    # Not even a hint that the ticket exists: reads answer 404, like a random id.
    assert_error(other.get(f"/tickets/{tid}"), 404, "not_found")
    assert_error(other.get(f"/tickets/{uuid.uuid4()}"), 404, "not_found")
    # And the owner's ticket is unchanged.
    fresh = owner.get(f"/tickets/{tid}").json()
    assert fresh["status"] == t["status"] and fresh.get("comment_count", 0) == t.get(
        "comment_count", 0
    )


def test_attachment_id_from_another_ticket_is_refused(login: Callable[..., Session]) -> None:
    a, b = login(EMPLOYEE), login(EMPLOYEE_2)
    ta, tb = _ticket(a), _ticket(b)
    att = a.post(
        f"/tickets/{ta['id']}/attachments", files={"file": ("s.png", PNG, "image/png")}
    ).json()
    # B pairs their own ticket id with A's attachment id.
    assert_error(b.get(f"/tickets/{tb['id']}/attachments/{att['id']}"), 404)


def test_internal_notes_never_reach_the_requester(login: Callable[..., Session]) -> None:
    emp, eng = login(EMPLOYEE), login(ENGINEER)
    t = _ticket(emp)
    note = eng.post(
        f"/tickets/{t['id']}/comments",
        json={"body": "Internal: user's machine is on the watch list", "is_internal": True},
    )
    assert note.status_code == 201, note.text
    detail = emp.get(f"/tickets/{t['id']}").json()
    assert "watch list" not in str(detail)
    assert "watch list" not in emp.get(f"/tickets/{t['id']}/history").text
    assert "watch list" in eng.get(f"/tickets/{t['id']}").text


def test_copilot_conversations_are_private(login: Callable[..., Session]) -> None:
    a, b = login(ENGINEER), login(ENGINEER_2)
    conv = a.post("/copilot/conversations", json={}).json()
    assert_error(b.get(f"/copilot/conversations/{conv['id']}"), 404)
    resp = b.post(f"/copilot/conversations/{conv['id']}/messages", json={"content": "hi"})
    assert resp.status_code == 404
    assert_error(b.post(f"/copilot/conversations/{conv['id']}/create-ticket", json={}), 404)
    assert conv["id"] not in {c["id"] for c in b.get("/copilot/conversations").json()}


def test_sessions_and_notifications_are_per_user(login: Callable[..., Session]) -> None:
    a, b = login(EMPLOYEE), login(EMPLOYEE_2)
    a_sessions = a.get("/auth/sessions").json()
    target = a_sessions[0]["id"] if isinstance(a_sessions, list) else a_sessions["items"][0]["id"]
    assert b.delete(f"/auth/sessions/{target}").status_code == 404
    assert a.get("/auth/me").status_code == 200  # A's session survived
    # Marking someone else's notification as read is a silent no-op.
    eng = login(ENGINEER)
    t = _ticket(a)
    eng.post(f"/tickets/{t['id']}/comments", json={"body": "Looking into it now."})
    unread = [n for n in a.get("/notifications").json()["items"] if not n["read_at"]]
    assert unread
    b.post("/notifications/read", json={"ids": [n["id"] for n in unread]})
    still = {n["id"] for n in a.get("/notifications").json()["items"] if not n["read_at"]}
    assert {n["id"] for n in unread} <= still


def test_engineers_cannot_cancel_or_read_each_others_automation_requests(
    login: Callable[..., Session],
) -> None:
    a, b, admin = login(ENGINEER), login(ENGINEER_2), login(ADMIN)
    admin.post("/automation/environment/reset")
    req = a.post(
        "/automation/requests",
        json={
            "workflow_key": "unlock_account",
            "params": {"account_email": EMPLOYEE},
            "justification": "User locked out after a password change.",
        },
    ).json()
    assert b.get(f"/automation/requests/{req['id']}").status_code in (403, 404)
    assert b.post(f"/automation/requests/{req['id']}/cancel", json={}).status_code in (403, 404)
    assert a.get(f"/automation/requests/{req['id']}").json()["status"] == "pending"
    a.post(f"/automation/requests/{req['id']}/cancel", json={})


# ------------------------------------------------------------------ cross-tenant


@pytest.fixture
def other_tenant(make_client: Callable[[], TestClient]) -> Iterator[Session]:
    """A second tenant with an all-permissions admin, signed in with a minted token."""
    from datetime import UTC, datetime, timedelta

    from nexops.core.config import get_settings
    from nexops.core.security import AccessClaims, create_access_token, hash_token
    from nexops.modules.identity.infrastructure.models import (
        Permission,
        Role,
        Tenant,
        User,
        UserSession,
    )

    with _db() as db:
        tenant = Tenant(name="Other Corp (synthetic)", slug=f"other-{uuid.uuid4().hex[:8]}")
        db.add(tenant)
        db.flush()
        role = Role(tenant_id=tenant.id, key="it_admin", name="IT Admin", is_system=True)
        role.permissions = list(db.scalars(select(Permission)))
        user = User(
            tenant_id=tenant.id,
            email="mallory@other.example.com",
            full_name="Mallory (other tenant)",
            status="active",
        )
        user.roles = [role]
        db.add_all([role, user])
        db.flush()
        sess = UserSession(
            tenant_id=tenant.id,
            user_id=user.id,
            refresh_token_hash=hash_token(uuid.uuid4().hex),
            family_id=uuid.uuid4(),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        db.add(sess)
        db.commit()
        token, _ = create_access_token(AccessClaims(user.id, tenant.id, sess.id), get_settings())
        tenant_id = tenant.id

    s = Session.__new__(Session)
    s.client = make_client()
    s.token, s.csrf, s.user = token, "", {"id": "mallory"}
    yield s
    with _db() as db:
        from sqlalchemy import delete

        from nexops.modules.identity.infrastructure.models import (
            Role as R,
        )
        from nexops.modules.identity.infrastructure.models import (
            User as U,
        )
        from nexops.modules.identity.infrastructure.models import (
            UserSession as US,
        )

        db.execute(delete(US).where(US.tenant_id == tenant_id))
        for u in db.scalars(select(U).where(U.tenant_id == tenant_id)):
            u.roles = []
        db.flush()
        db.execute(delete(U).where(U.tenant_id == tenant_id))
        db.execute(delete(R).where(R.tenant_id == tenant_id))
        db.commit()


def test_other_tenant_sees_nothing_of_ours(
    login: Callable[..., Session], other_tenant: Session
) -> None:
    emp = login(EMPLOYEE)
    t = _ticket(emp, "Cross-tenant probe ticket")
    m = other_tenant
    assert m.get("/auth/me").status_code == 200  # the token itself is valid
    assert_error(m.get(f"/tickets/{t['id']}"), 404)
    assert_error(m.patch(f"/tickets/{t['id']}", json={"priority": "P1"}), 404)
    assert m.post(f"/tickets/{t['id']}/comments", json={"body": "x"}).status_code == 404
    assert m.get("/tickets").json()["items"] == []
    assert emp.user["id"] not in {u["id"] for u in m.get("/users").json()["items"]}
    assert m.get("/audit-logs").json()["items"] == []
    assert m.get("/kb/articles").json()["items"] == []
    summary = m.get("/dashboard/summary").json()
    assert summary["total_tickets"] == 0 if "total_tickets" in summary else True
