"""Day 7: assignment-group management and resending invitations (admin features)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.api.conftest import ADMIN, EMPLOYEE, ENGINEER, ENGINEER_2, Session, assert_error
from tests.api.test_auth import _mailbox_token

pytestmark = pytest.mark.db


def _uid(s: Session) -> str:
    return str(s.user["id"])


def _audit_actions(admin: Session, entity_id: str) -> list[str]:
    items: list[dict[str, Any]] = admin.get("/audit-logs", params={"limit": 100}).json()["items"]
    return [r["action"] for r in items if r["entity_id"] == entity_id]


def test_admin_creates_updates_and_deletes_a_group(login: Callable[..., Session]) -> None:
    admin, eng, eng2 = login(ADMIN), login(ENGINEER), login(ENGINEER_2)
    created = admin.post(
        "/admin/assignment-groups",
        json={"name": "  Cloud Ops ", "description": "AWS and Azure", "member_ids": [_uid(eng)]},
    )
    assert created.status_code == 201, created.text
    g = created.json()
    assert g["name"] == "Cloud Ops" and g["description"] == "AWS and Azure"
    assert [m["id"] for m in g["members"]] == [_uid(eng)]
    # engineers see it in the list used by the assign dialog
    assert any(x["id"] == g["id"] for x in eng.get("/assignment-groups").json())

    dup = admin.post("/admin/assignment-groups", json={"name": "Cloud Ops"})
    assert_error(dup, 409, "group_exists")

    upd = admin.patch(
        f"/admin/assignment-groups/{g['id']}",
        json={"name": "Cloud Operations", "member_ids": [_uid(eng), _uid(eng2)]},
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["name"] == "Cloud Operations"
    assert {m["id"] for m in upd.json()["members"]} == {_uid(eng), _uid(eng2)}
    assert upd.json()["description"] == "AWS and Azure"  # untouched field kept

    assert_error(admin.patch(f"/admin/assignment-groups/{g['id']}", json={}), 422)

    assert admin.delete(f"/admin/assignment-groups/{g['id']}").status_code == 204
    assert not any(x["id"] == g["id"] for x in admin.get("/assignment-groups").json())
    assert_error(admin.delete(f"/admin/assignment-groups/{g['id']}"), 404)
    actions = _audit_actions(admin, g["id"])
    assert {
        "assignment_group.created",
        "assignment_group.updated",
        "assignment_group.deleted",
    } <= set(actions)


def test_members_must_be_it_staff(login: Callable[..., Session]) -> None:
    admin, emp = login(ADMIN), login(EMPLOYEE)
    bad = admin.post(
        "/admin/assignment-groups", json={"name": "Has employee", "member_ids": [_uid(emp)]}
    )
    err = assert_error(bad, 422)
    assert err["details"][0]["field"] == "member_ids"
    # nothing was created by the failed request
    assert not any(x["name"] == "Has employee" for x in admin.get("/assignment-groups").json())


def test_group_with_open_tickets_cannot_be_deleted(login: Callable[..., Session]) -> None:
    admin, emp, eng = login(ADMIN), login(EMPLOYEE), login(ENGINEER)
    g = admin.post(
        "/admin/assignment-groups", json={"name": "Busy group", "member_ids": [_uid(eng)]}
    ).json()
    cat = next(c for c in emp.get("/ticket-categories").json() if c["name"] == "Hardware")
    t = emp.post(
        "/tickets",
        json={
            "title": "Dock not charging",
            "description": "USB-C dock stopped charging.",
            "category_id": cat["id"],
            "subcategory_id": cat["subcategories"][0]["id"],
        },
    ).json()
    moved = eng.post(f"/tickets/{t['id']}/assign", json={"assignment_group_id": g["id"]})
    assert moved.status_code == 200, moved.text
    assert_error(admin.delete(f"/admin/assignment-groups/{g['id']}"), 409, "group_in_use")


def test_only_admins_manage_groups(login: Callable[..., Session]) -> None:
    eng = login(ENGINEER)
    assert_error(eng.post("/admin/assignment-groups", json={"name": "Nope"}), 403)
    some = eng.get("/assignment-groups").json()[0]
    assert_error(eng.patch(f"/admin/assignment-groups/{some['id']}", json={"name": "X"}), 403)
    assert_error(eng.delete(f"/admin/assignment-groups/{some['id']}"), 403)


def test_resend_invitation_revokes_the_old_link(
    make_client: Callable[[], TestClient], login: Callable[..., Session]
) -> None:
    admin = login(ADMIN)
    email = "resend.check@demo.example.com"
    invited = admin.post(
        "/users/invitations",
        json={"email": email, "full_name": "Resend Check", "role_keys": ["employee"]},
    )
    assert invited.status_code == 201, invited.text
    user_id = invited.json()["id"]
    first = _mailbox_token("accept-invite", email)

    again = admin.post(f"/users/{user_id}/invitations")
    assert again.status_code == 201 and again.json()["status"] == "invited"
    second = _mailbox_token("accept-invite", email)
    assert second != first

    client = make_client()
    assert_error(
        client.post(
            "/api/v1/auth/invitations/accept",
            json={"token": first, "full_name": "Resend Check", "password": "Welcome-To-NexOps-1"},
        ),
        400,
        "invalid_token",
    )
    ok = client.post(
        "/api/v1/auth/invitations/accept",
        json={"token": second, "full_name": "Resend Check", "password": "Welcome-To-NexOps-1"},
    )
    assert ok.status_code == 200, ok.text
    # once accepted there is nothing to resend
    assert_error(admin.post(f"/users/{user_id}/invitations"), 409, "not_invited")
    assert "user.invitation_resent" in _audit_actions(admin, user_id)


def test_resend_invitation_needs_user_manage(login: Callable[..., Session]) -> None:
    eng, admin = login(ENGINEER), login(ADMIN)
    assert_error(eng.post(f"/users/{_uid(admin)}/invitations"), 403)
    assert_error(admin.post("/users/00000000-0000-0000-0000-000000000000/invitations"), 404)
    assert_error(admin.post(f"/users/{_uid(admin)}/invitations"), 409, "not_invited")


def test_agent_queues_and_my_groups_filter(login: Callable[..., Session]) -> None:
    admin, eng, emp = login(ADMIN), login(ENGINEER), login(EMPLOYEE)
    g = admin.post(
        "/admin/assignment-groups", json={"name": "Queue test", "member_ids": [_uid(eng)]}
    ).json()
    before = eng.get("/tickets/queues").json()
    assert set(before) == {"mine", "my_groups", "unassigned", "at_risk", "breached", "open"}
    cat = next(c for c in emp.get("/ticket-categories").json() if c["name"] == "Hardware")
    t = emp.post(
        "/tickets",
        json={
            "title": "Monitor flickers",
            "description": "External monitor flickers.",
            "category_id": cat["id"],
            "subcategory_id": cat["subcategories"][0]["id"],
        },
    ).json()
    moved = eng.post(f"/tickets/{t['id']}/assign", json={"assignment_group_id": g["id"]})
    assert moved.status_code == 200, moved.text
    after = eng.get("/tickets/queues").json()
    assert after["my_groups"] == before["my_groups"] + 1
    assert after["open"] == before["open"] + 1
    # auto-assign gave the new ticket an engineer, so it is not in the unassigned queue
    assert t["assignee"] is not None
    mine = eng.get("/tickets", params={"my_groups": "true", "limit": 100}).json()["items"]
    assert t["id"] in {x["id"] for x in mine}
    assert all(x["assignment_group"] for x in mine)
    # admin is not in the group: the same filter does not show it
    other = admin.get("/tickets", params={"my_groups": "true", "limit": 100}).json()["items"]
    assert t["id"] not in {x["id"] for x in other}
    assert_error(emp.get("/tickets/queues"), 403)
