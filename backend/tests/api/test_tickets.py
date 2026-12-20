"""Ticket lifecycle end to end, plus the permission and state rules around it."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from typing import Any

import pytest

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

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _category(s: Session, name: str = "Hardware") -> tuple[str, str]:
    cat = next(c for c in s.get("/ticket-categories").json() if c["name"] == name)
    return cat["id"], cat["subcategories"][0]["id"]


def _create(s: Session, **extra: Any) -> dict[str, Any]:
    cat, sub = _category(s)
    body = {
        "title": "Laptop very slow",
        "description": "It takes ten minutes to boot.",
        "category_id": cat,
        "subcategory_id": sub,
        **extra,
    }
    resp = s.post("/tickets", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


def test_full_workflow_employee_to_resolution_updates_dashboard(
    login: Callable[..., Session],
) -> None:
    emp, eng, admin = login(EMPLOYEE), login(ENGINEER), login(ADMIN)
    before = admin.get("/dashboard/summary", params={"range": "7d"}).json()

    t = _create(emp)
    assert t["status"] == "new" and t["priority"] == "P3" and t["number"].startswith("PD-")
    assert t["assignment_group"]["name"] == "Desktop Support"  # category default group
    assert t["sla_state"] == "ok" and t["resolution_due_at"] and t["is_synthetic"] is False
    assert t["category_set_by"] == "human" and t["priority_set_by"] is None

    # Engineer sees it in the group queue and receives a queue notification.
    queue = eng.get(
        "/tickets", params={"group_id": t["assignment_group"]["id"], "status": "new"}
    ).json()
    assert t["id"] in [x["id"] for x in queue["items"]]
    assert any(n["kind"] == "ticket_queued" for n in eng.get("/notifications").json()["items"])

    assigned = eng.post(f"/tickets/{t['id']}/assign", json={"assignee_id": eng.user["id"]}).json()
    assert assigned["status"] == "triaged" and assigned["assignee"]["id"] == eng.user["id"]

    assert (
        eng.post(
            f"/tickets/{t['id']}/comments",
            json={"body": "Checking disk health", "is_internal": True},
        ).status_code
        == 201
    )
    assert (
        eng.post(
            f"/tickets/{t['id']}/comments", json={"body": "Can you restart and try again?"}
        ).status_code
        == 201
    )
    waiting = eng.patch(f"/tickets/{t['id']}", json={"status": "in_progress"}).json()
    waiting = eng.patch(f"/tickets/{t['id']}", json={"status": "waiting_on_user"}).json()
    assert waiting["sla_state"] == "paused" and waiting["first_response_at"]

    # Employee does not see internal notes; their reply resumes work automatically.
    mine = emp.get(f"/tickets/{t['id']}").json()
    assert [c["is_internal"] for c in mine["comments"]] == [False]
    assert (
        emp.post(
            f"/tickets/{t['id']}/comments", json={"body": "Restarted, still slow."}
        ).status_code
        == 201
    )
    resumed = eng.get(f"/tickets/{t['id']}").json()
    assert resumed["status"] == "in_progress" and resumed["sla_state"] != "paused"

    resolved = eng.post(
        f"/tickets/{t['id']}/resolve", json={"resolution_notes": "Replaced the SSD and reimaged."}
    ).json()
    assert (
        resolved["status"] == "resolved"
        and resolved["sla_state"] == "met"
        and resolved["resolved_at"]
    )
    assert any(n["kind"] == "ticket_resolved" for n in emp.get("/notifications").json()["items"])
    assert (
        emp.put(f"/tickets/{t['id']}/rating", json={"score": 5, "comment": "Fast"}).status_code
        == 204
    )
    assert emp.get(f"/tickets/{t['id']}").json()["rating"] == 5

    after = admin.get("/dashboard/summary", params={"range": "7d"}).json()
    assert after["total"]["value"] == before["total"]["value"] + 1
    assert after["resolved"]["value"] == before["resolved"]["value"] + 1
    activity = admin.get("/dashboard/activity", params={"limit": 5}).json()
    assert {"ticket_created", "ticket_resolved"} <= {
        a["kind"] for a in activity if a["ticket_id"] == t["id"]
    }

    history = [h["event"] for h in eng.get(f"/tickets/{t['id']}/history").json()]
    assert history[0] == "created" and "internal_note_added" in history and "rated" in history
    assert "internal_note_added" not in [
        h["event"] for h in emp.get(f"/tickets/{t['id']}/history").json()
    ]
    audit = admin.get("/audit-logs", params={"entity_type": "ticket", "limit": 100}).json()["items"]
    assert {"ticket.created", "ticket.assigned", "ticket.resolved", "ticket.rated"} <= {
        a["action"] for a in audit if a["entity_id"] == t["id"]
    }


def test_employee_only_sees_own_tickets(login: Callable[..., Session]) -> None:
    a, b = login(EMPLOYEE), login(EMPLOYEE_2)
    t = _create(a)
    assert_error(b.get(f"/tickets/{t['id']}"), 404, "not_found")
    assert all(
        x["requester"]["id"] == b.user["id"]
        for x in b.get("/tickets", params={"limit": 100}).json()["items"]
    )
    assert_error(b.post(f"/tickets/{t['id']}/comments", json={"body": "hi"}), 404)
    assert_error(a.patch(f"/tickets/{t['id']}", json={"priority": "P1"}), 403, "forbidden")
    assert_error(
        a.post(f"/tickets/{t['id']}/resolve", json={"resolution_notes": "fixed it myself"}), 403
    )
    assert_error(
        a.post(f"/tickets/{t['id']}/comments", json={"body": "x", "is_internal": True}), 403
    )


def test_validation_and_state_rules(login: Callable[..., Session]) -> None:
    emp, eng = login(EMPLOYEE), login(ENGINEER)
    assert_error(
        emp.post("/tickets", json={"title": "x", "description": "short"}), 422, "validation_error"
    )
    assert_error(
        emp.post(
            "/tickets",
            json={"title": "Outage", "description": "Everything is down", "priority": "P1"},
        ),
        422,
    )
    hw, _ = _category(emp)
    _, net_sub = _category(emp, "Network")
    assert_error(
        emp.post(
            "/tickets",
            json={
                "title": "Bad pair",
                "description": "Wrong subcategory",
                "category_id": hw,
                "subcategory_id": net_sub,
            },
        ),
        422,
    )
    t = _create(emp)
    assert_error(eng.patch(f"/tickets/{t['id']}", json={"status": "resolved"}), 409, "use_action")
    assert_error(
        eng.post(f"/tickets/{t['id']}/reopen", json={"reason": "not resolved yet"}),
        409,
        "invalid_transition",
    )
    assert_error(emp.put(f"/tickets/{t['id']}/rating", json={"score": 4}), 409, "not_resolved")
    assert_error(
        eng.post(f"/tickets/{t['id']}/assign", json={"assignee_id": login(EMPLOYEE_2).user["id"]}),
        422,
    )
    assert_error(eng.post(f"/tickets/{t['id']}/assign", json={}), 422)
    closed = eng.patch(f"/tickets/{t['id']}", json={"status": "closed"}).json()
    assert closed["status"] == "closed"
    assert_error(
        eng.patch(f"/tickets/{t['id']}", json={"title": "Changed title"}), 409, "ticket_closed"
    )
    assert_error(
        emp.post(f"/tickets/{t['id']}/comments", json={"body": "hello?"}), 409, "ticket_closed"
    )


def test_priority_change_recomputes_sla(login: Callable[..., Session]) -> None:
    emp, eng = login(EMPLOYEE), login(ENGINEER)
    t = _create(emp)
    p1 = eng.patch(f"/tickets/{t['id']}", json={"priority": "P1", "severity": "critical"}).json()
    assert p1["priority_set_by"] == "human" and p1["resolution_due_at"] < t["resolution_due_at"]


def test_escalation_rules(login: Callable[..., Session]) -> None:
    emp, eng = login(EMPLOYEE), login(ENGINEER)
    t = _create(emp)
    first = emp.post(
        f"/tickets/{t['id']}/escalate", json={"reason": "Blocking month-end close"}
    ).json()
    assert first["status"] == "escalated" and first["escalation_level"] == 1
    assert_error(
        emp.post(f"/tickets/{t['id']}/escalate", json={"reason": "Still blocking us"}),
        409,
        "already_escalated",
    )
    second = eng.post(
        f"/tickets/{t['id']}/escalate", json={"reason": "Needs vendor support"}
    ).json()
    assert second["escalation_level"] == 2
    assert_error(
        login(EMPLOYEE_2).post(f"/tickets/{t['id']}/escalate", json={"reason": "not mine at all"}),
        404,
    )


def test_reopen_by_requester(login: Callable[..., Session]) -> None:
    emp, eng = login(EMPLOYEE), login(ENGINEER)
    t = _create(emp)
    eng.post(f"/tickets/{t['id']}/resolve", json={"resolution_notes": "Cleared temp files."})
    reopened = emp.post(
        f"/tickets/{t['id']}/reopen", json={"reason": "Slow again after a day"}
    ).json()
    assert reopened["status"] == "in_progress" and reopened["resolved_at"] is None


def test_attachments_checked_by_content_and_size(login: Callable[..., Session]) -> None:
    emp, other, eng = login(EMPLOYEE), login(EMPLOYEE_2), login(ENGINEER)
    t = _create(emp)
    ok = emp.post(
        f"/tickets/{t['id']}/attachments", files={"file": ("screen.png", PNG, "image/png")}
    )
    assert ok.status_code == 201 and ok.json()["content_type"] == "image/png"
    att = ok.json()["id"]
    exe_as_png = emp.post(
        f"/tickets/{t['id']}/attachments",
        files={"file": ("x.png", b"MZ\x90\x00\x03" + b"\x00" * 10, "image/png")},
    )
    assert_error(exe_as_png, 415, "unsupported_media_type")
    wrong_ext = emp.post(
        f"/tickets/{t['id']}/attachments",
        files={"file": ("notes.exe", b"plain text", "text/plain")},
    )
    assert_error(wrong_ext, 415)
    big = emp.post(
        f"/tickets/{t['id']}/attachments",
        files={"file": ("big.txt", b"a" * (1024 * 1024 + 1), "text/plain")},
    )
    assert_error(big, 413, "payload_too_large")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", "<w/>")
    docx = eng.post(
        f"/tickets/{t['id']}/attachments",
        files={"file": ("report.docx", buf.getvalue(), "application/octet-stream")},
    )
    assert docx.status_code == 201 and "wordprocessingml" in docx.json()["content_type"]

    dl = eng.get(f"/tickets/{t['id']}/attachments/{att}")
    assert dl.status_code == 200 and dl.content == PNG
    assert (
        dl.headers["content-disposition"].startswith("attachment")
        and dl.headers["x-content-type-options"] == "nosniff"
    )
    assert_error(other.get(f"/tickets/{t['id']}/attachments/{att}"), 404)


def test_links_and_related(login: Callable[..., Session]) -> None:
    emp, eng = login(EMPLOYEE), login(ENGINEER)
    a, b = _create(emp), _create(emp, title="Laptop slow again")
    assert (
        eng.post(
            f"/tickets/{b['id']}/related",
            json={"target_ticket_id": a["id"], "link_type": "duplicate_of"},
        ).status_code
        == 201
    )
    assert_error(
        eng.post(
            f"/tickets/{b['id']}/related",
            json={"target_ticket_id": a["id"], "link_type": "duplicate_of"},
        ),
        409,
    )
    assert_error(
        eng.post(
            f"/tickets/{b['id']}/related",
            json={"target_ticket_id": b["id"], "link_type": "related_to"},
        ),
        422,
    )
    related = eng.get(f"/tickets/{a['id']}/related").json()
    assert related[0]["ticket"]["id"] == b["id"] and related[0]["direction"] == "incoming"
    assert_error(emp.get(f"/tickets/{a['id']}/related"), 403)


def test_list_filters_search_sort_and_cursor_pagination(login: Callable[..., Session]) -> None:
    eng = login(ENGINEER_2)
    seen: list[str] = []
    cursor = None
    for _ in range(3):
        page = eng.get(
            "/tickets",
            params={"limit": 5, "sort": "priority", **({"cursor": cursor} if cursor else {})},
        ).json()
        seen += [x["id"] for x in page["items"]]
        cursor = page["next_cursor"]
    assert len(seen) == len(set(seen)) == 15
    full = eng.get("/tickets", params={"limit": 15, "sort": "priority"}).json()["items"]
    assert [x["id"] for x in full] == seen
    assert [x["priority"] for x in full] == sorted(x["priority"] for x in full)

    t = _create(login(EMPLOYEE), title="Unique zebra printer problem")
    desk = login(ENGINEER)  # Desktop Support owns Hardware tickets
    found = desk.get("/tickets", params={"q": "zebra"}).json()["items"]
    assert [x["id"] for x in found] == [t["id"]]
    assert desk.get("/tickets", params={"q": t["number"]}).json()["items"][0]["id"] == t["id"]
    # the Network engineer works another queue and cannot see it at all
    assert eng.get("/tickets", params={"q": "zebra"}).json()["items"] == []
    for sla in ("breached", "at_risk", "ok"):
        items = eng.get("/tickets", params={"sla": sla, "limit": 50}).json()["items"]
        assert all(x["sla_state"] == sla for x in items), sla
    unassigned = eng.get("/tickets", params={"assignee_id": "none", "status": ["new"]}).json()[
        "items"
    ]
    assert all(x["assignee"] is None and x["status"] == "new" for x in unassigned)
    assert_error(eng.get("/tickets", params={"cursor": "not-a-cursor"}), 400, "invalid_cursor")
    assert_error(eng.get("/tickets", params={"assignee_id": "bogus"}), 422)


def test_create_is_idempotent_with_key(login: Callable[..., Session]) -> None:
    emp = login(EMPLOYEE)
    cat, _ = _category(emp)
    body = {
        "title": "Monitor flickers",
        "description": "Second monitor flickers.",
        "category_id": cat,
    }
    one = emp.post("/tickets", json=body, headers={"Idempotency-Key": "abc-123"})
    two = emp.post("/tickets", json=body, headers={"Idempotency-Key": "abc-123"})
    assert one.status_code == two.status_code == 201 and one.json()["id"] == two.json()["id"]


def test_categories_and_groups(login: Callable[..., Session]) -> None:
    emp, eng = login(EMPLOYEE), login(ENGINEER)
    cats = emp.get("/ticket-categories").json()
    assert {"Hardware", "Software", "Network", "Access", "Security", "Other"} <= {
        c["name"] for c in cats
    }
    groups = eng.get("/assignment-groups").json()
    desk = next(g for g in groups if g["name"] == "Desktop Support")
    assert eng.user["id"] in [m["id"] for m in desk["members"]]
    assert_error(emp.get("/assignment-groups"), 403)
