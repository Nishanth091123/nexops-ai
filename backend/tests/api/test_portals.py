"""Three role portals: Employee, Agent (engineer) and Management (IT Manager / Owner).

Covers the access rules (engineers see only their own queues), auto-assign, the expected fix
date, the employee/engineer/manager conversation, spare-part requests with approval, management
reports (with a clearly labelled AI draft), the management dashboard drill-down data and the
Owner account setup command.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from nexops.ai_platform.gateway import LlmGateway, LlmResult, Usage, set_gateway_override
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

OWNER_EMAIL = "owner.portal@example.com"
OWNER_PASSWORD = "Owner-Portal#2026x"


def _category(s: Session, name: str) -> tuple[str, str]:
    cat = next(c for c in s.get("/ticket-categories").json() if c["name"] == name)
    return cat["id"], cat["subcategories"][0]["id"]


def _raise(s: Session, category: str, title: str = "Laptop fan is very loud") -> dict[str, Any]:
    cat, sub = _category(s, category)
    resp = s.post(
        "/tickets",
        json={
            "title": title,
            "description": "It started this morning and gets worse.",
            "category_id": cat,
            "subcategory_id": sub,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


@pytest.fixture
def owner(login: Callable[..., Session], api_database: str) -> Session:
    from nexops.core.config import get_settings
    from nexops.db.session import get_sessionmaker
    from nexops.owner import ensure_owner

    with get_sessionmaker()() as db:
        ensure_owner(
            db, get_settings(), email=OWNER_EMAIL, full_name="Portal Owner", password=OWNER_PASSWORD
        )
    return login(OWNER_EMAIL, OWNER_PASSWORD)


# ------------------------------------------------------------------------------ access rules
def test_engineer_sees_only_own_group_tickets(login: Callable[..., Session]) -> None:
    emp, desk, net, admin = login(EMPLOYEE), login(ENGINEER), login(ENGINEER_2), login(ADMIN)
    t = _raise(emp, "Network", "Office Wi-Fi drops every hour")
    assert t["assignment_group"]["name"] == "Network Operations"

    assert net.get(f"/tickets/{t['id']}").status_code == 200
    # Desktop Support engineer: the ticket does not exist for them (404, not 403).
    assert_error(desk.get(f"/tickets/{t['id']}"), 404)
    assert_error(desk.post(f"/tickets/{t['id']}/comments", json={"body": "hi"}), 404)
    assert_error(desk.put(f"/tickets/{t['id']}/eta", json={"eta_at": None}), 404)
    listed = desk.get("/tickets", params={"limit": 100, "q": "Wi-Fi drops every hour"}).json()
    assert listed["items"] == []
    my_groups = {
        g["id"]
        for g in admin.get("/assignment-groups").json()
        if desk.user["id"] in {m["id"] for m in g["members"]}
    }
    for item in desk.get("/tickets", params={"limit": 100}).json()["items"]:
        group = (item["assignment_group"] or {}).get("id")
        mine = desk.user["id"] in {
            (item["assignee"] or {}).get("id"),
            item["requester"]["id"],
        }
        assert group in my_groups or mine, item["number"]
    # Managers see every department and group.
    assert admin.get(f"/tickets/{t['id']}").status_code == 200


def test_engineer_and_employee_have_no_management_screens(login: Callable[..., Session]) -> None:
    for s in (login(ENGINEER), login(EMPLOYEE)):
        for path in (
            "/dashboard/summary",
            "/dashboard/breakdown",
            "/dashboard/critical",
            "/part-requests",
            "/reports",
            "/users",
        ):
            assert_error(s.get(path), 403)


def test_owner_setup_gives_full_access_and_can_be_rerun(
    owner: Session, login: Callable[..., Session]
) -> None:
    assert owner.user["roles"] == ["owner"]
    me = owner.get("/auth/me").json()
    assert "ticket.read.all_groups" in me["permissions"] and "parts.approve" in me["permissions"]
    assert "role.manage" in me["permissions"]
    for path in ("/dashboard/summary", "/dashboard/critical", "/part-requests", "/users"):
        assert owner.get(path).status_code == 200, path

    from nexops.core.config import get_settings
    from nexops.db.session import get_sessionmaker
    from nexops.owner import OwnerSetupError, ensure_owner

    with get_sessionmaker()() as db:
        again = ensure_owner(
            db,
            get_settings(),
            email=OWNER_EMAIL.upper(),
            full_name="Portal Owner",
            password="Changed-Owner#2026",
        )
        assert not again.created
        with pytest.raises(OwnerSetupError):
            ensure_owner(db, get_settings(), email="x@example.com", full_name="X", password="short")
        with pytest.raises(OwnerSetupError):
            ensure_owner(db, get_settings(), email="nope", full_name="X", password=OWNER_PASSWORD)
    assert login(OWNER_EMAIL, "Changed-Owner#2026").user["id"] == owner.user["id"]
    # Put the original password back for other tests in this module.
    with get_sessionmaker()() as db:
        ensure_owner(
            db, get_settings(), email=OWNER_EMAIL, full_name="Portal Owner", password=OWNER_PASSWORD
        )


# ------------------------------------------------------------------------------ auto-assign
def test_new_ticket_is_auto_assigned_to_least_loaded_engineer(
    login: Callable[..., Session],
) -> None:
    emp = login(EMPLOYEE_2)
    t = _raise(emp, "Hardware", "Keyboard keys stuck")
    assert t["assignment_group"]["name"] == "Desktop Support"
    assignee = t["assignee"]
    assert assignee is not None and assignee["full_name"] in {"Arjun Mehta", "Kavya Iyer"}
    history = login(ADMIN).get(f"/tickets/{t['id']}/history").json()
    auto = [h for h in history if h["event"] == "assigned"]
    assert auto and auto[0]["actor_type"] == "system"

    # A ticket with no category goes to the first-line Service Desk queue.
    plain = emp.post(
        "/tickets", json={"title": "Question about my account", "description": "Who do I ask?"}
    ).json()
    assert plain["assignment_group"]["name"] == "Service Desk"


# ------------------------------------------------------------------- ETA + conversation
def test_eta_conversation_badges_and_waiting_on_you(login: Callable[..., Session]) -> None:
    emp, eng, admin = login(EMPLOYEE), login(ENGINEER), login(ADMIN)
    t = _raise(emp, "Hardware", "Docking station not charging")
    eng.post(f"/tickets/{t['id']}/assign", json={"assignee_id": eng.user["id"]})

    eta = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)
    resp = eng.put(f"/tickets/{t['id']}/eta", json={"eta_at": eta.isoformat()})
    assert resp.status_code == 200, resp.text
    assert datetime.fromisoformat(resp.json()["eta_at"]) == eta
    assert_error(emp.put(f"/tickets/{t['id']}/eta", json={"eta_at": None}), 403)
    past = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    assert_error(eng.put(f"/tickets/{t['id']}/eta", json={"eta_at": past}), 422)

    # The requester is told about the date.
    notes = emp.get("/notifications").json()
    items = notes["items"] if isinstance(notes, dict) else notes
    assert any("expected" in (n["title"] + (n.get("body") or "")).lower() for n in items)

    eng.post(f"/tickets/{t['id']}/comments", json={"body": "Please try another USB-C port."})
    eng.post(f"/tickets/{t['id']}/comments", json={"body": "Check warranty", "is_internal": True})
    admin.post(f"/tickets/{t['id']}/comments", json={"body": "Manager here: priority noted."})
    emp.post(f"/tickets/{t['id']}/comments", json={"body": "Tried it, still not charging."})

    staff_view = eng.get(f"/tickets/{t['id']}").json()
    roles = [(c["author_role"], c["is_internal"]) for c in staff_view["comments"]]
    assert ("engineer", False) in roles and ("engineer", True) in roles
    assert ("manager", False) in roles and ("requester", False) in roles
    emp_view = emp.get(f"/tickets/{t['id']}").json()
    assert all(not c["is_internal"] for c in emp_view["comments"])
    assert emp_view["eta_at"] and emp_view["assignee_email"] == "arjun.mehta@demo.example.com"
    assert staff_view["requester_email"] == EMPLOYEE

    # "Waiting on you" pauses the SLA; the requester's reply resumes work.
    eng.patch(f"/tickets/{t['id']}", json={"status": "in_progress"})
    paused = eng.patch(f"/tickets/{t['id']}", json={"status": "waiting_on_user"})
    assert paused.status_code == 200, paused.text
    assert paused.json()["status"] == "waiting_on_user"
    emp.post(f"/tickets/{t['id']}/comments", json={"body": "Here is the photo you asked for."})
    assert emp.get(f"/tickets/{t['id']}").json()["status"] == "in_progress"


# -------------------------------------------------------------------------------- parts
def test_part_request_approval_flow(owner: Session, login: Callable[..., Session]) -> None:
    emp, eng, admin = login(EMPLOYEE), login(ENGINEER), login(ADMIN)
    t = _raise(emp, "Hardware", "Laptop battery swollen")
    body = {"item": "Laptop battery 65Wh", "quantity": 1, "reason": "Battery is swollen; unsafe."}
    assert_error(emp.post(f"/tickets/{t['id']}/part-requests", json=body), 403)
    created = eng.post(f"/tickets/{t['id']}/part-requests", json=body)
    assert created.status_code == 201, created.text
    pr = created.json()
    assert pr["status"] == "requested" and pr["ticket"]["id"] == t["id"]
    assert eng.get(f"/tickets/{t['id']}").json()["waiting_for_parts"] is True

    # Engineers cannot approve; managers see it in their approvals inbox.
    assert_error(eng.post(f"/part-requests/{pr['id']}/decision", json={"decision": "approve"}), 403)
    inbox = admin.get("/part-requests").json()
    assert pr["id"] in {x["id"] for x in inbox}
    bell = admin.get("/notifications").json()
    bell_items = bell["items"] if isinstance(bell, dict) else bell
    assert any(n["title"].startswith("Approval needed: 1 x Laptop battery") for n in bell_items)

    # Ordered before approval is not allowed.
    assert_error(eng.post(f"/part-requests/{pr['id']}/status", json={"status": "ordered"}), 409)
    approved = owner.post(
        f"/part-requests/{pr['id']}/decision", json={"decision": "approve", "note": "OK"}
    ).json()
    assert approved["status"] == "approved" and approved["decided_by"]["full_name"]
    assert_error(
        admin.post(f"/part-requests/{pr['id']}/decision", json={"decision": "reject"}), 409
    )
    assert eng.get(f"/tickets/{t['id']}").json()["waiting_for_parts"] is True
    assert (
        eng.post(f"/part-requests/{pr['id']}/status", json={"status": "ordered"}).json()["status"]
        == "ordered"
    )
    assert (
        eng.post(f"/part-requests/{pr['id']}/status", json={"status": "received"}).json()["status"]
        == "received"
    )
    assert eng.get(f"/tickets/{t['id']}").json()["waiting_for_parts"] is False

    # Another group's engineer cannot touch it.
    assert_error(
        login(ENGINEER_2).post(f"/part-requests/{pr['id']}/status", json={"status": "cancelled"}),
        404,
    )


def test_manager_cannot_approve_own_part_request(
    owner: Session, login: Callable[..., Session]
) -> None:
    emp, admin = login(EMPLOYEE), login(ADMIN)
    t = _raise(emp, "Hardware", "Monitor cracked")
    pr = admin.post(
        f"/tickets/{t['id']}/part-requests",
        json={"item": "24-inch monitor", "reason": "Screen is cracked.", "estimated_cost": 9000},
    ).json()
    assert_error(
        admin.post(f"/part-requests/{pr['id']}/decision", json={"decision": "approve"}), 403
    )
    rejected = owner.post(
        f"/part-requests/{pr['id']}/decision", json={"decision": "reject", "note": "Use spare"}
    ).json()
    assert rejected["status"] == "rejected" and rejected["decision_note"] == "Use spare"


# ------------------------------------------------------------------------------ reports
class ReportLlm:
    name, model = "scripted", "scripted-report-model"

    def generate(
        self, system: str, user: str, *, schema: dict[str, Any] | None, params: dict[str, Any]
    ) -> LlmResult:
        text = json.dumps(
            {
                "summary": "Laptop would not start; fixed by replacing the charger.",
                "root_cause": "Faulty charger.",
                "fix": "Replaced the charger and tested a full charge cycle.",
                "parts_used": "1 x 65W USB-C charger",
            }
        )
        return LlmResult(text, self.name, self.model, Usage(80, 40))

    def stream(self, *a: Any, **k: Any) -> Iterator[str]:  # pragma: no cover - unused
        yield ""


def test_management_report_and_ai_draft(owner: Session, login: Callable[..., Session]) -> None:
    emp, eng = login(EMPLOYEE), login(ENGINEER)
    t = _raise(emp, "Hardware", "Laptop does not power on")
    assert eng.get(f"/tickets/{t['id']}/report").json() is None
    # Without an LLM the draft is refused, never invented.
    assert_error(eng.post(f"/tickets/{t['id']}/report/draft"), 503, "ai_not_configured")

    set_gateway_override(LlmGateway([ReportLlm()]))
    try:
        draft = eng.post(f"/tickets/{t['id']}/report/draft").json()
    finally:
        set_gateway_override(None)
    assert draft["ai_generated"] is True and draft["root_cause"] == "Faulty charger."
    assert eng.get(f"/tickets/{t['id']}/report").json() is None  # drafting saves nothing

    report = {
        "summary": draft["summary"],
        "root_cause": draft["root_cause"],
        "fix": draft["fix"],
        "parts_used": draft["parts_used"],
        "time_spent_minutes": 45,
    }
    saved = eng.put(f"/tickets/{t['id']}/report", json=report)
    assert saved.status_code == 200, saved.text
    assert saved.json()["time_spent_minutes"] == 45
    assert_error(emp.get(f"/tickets/{t['id']}/report"), 403)

    listed = owner.get("/reports").json()
    assert t["id"] in {r["ticket"]["id"] for r in listed}
    csv = owner.get("/reports/export")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert t["number"] in csv.text
    assert_error(eng.get("/reports"), 403)


# --------------------------------------------------------------- management dashboard data
def test_breakdown_critical_and_drill_down_filters(
    owner: Session, login: Callable[..., Session]
) -> None:
    emp = login(EMPLOYEE)
    cat, sub = _category(emp, "Network")
    p1 = emp.post(
        "/tickets",
        json={
            "title": "Whole floor offline",
            "description": "Nobody on floor 3 has network.",
            "category_id": cat,
            "subcategory_id": sub,
        },
    ).json()
    raised = owner.patch(f"/tickets/{p1['id']}", json={"priority": "P1"})
    assert raised.status_code == 200, raised.text

    breakdown = owner.get("/dashboard/breakdown", params={"range": "30d"}).json()
    groups = {g["name"]: g for g in breakdown["groups"]}
    assert groups["Network Operations"]["p1_open"] >= 1
    assert groups["Network Operations"]["open"] >= 1
    depts = {d["name"]: d for d in breakdown["departments"]}
    finance = depts["Finance"]  # Karthik's department
    assert finance["open"] >= 1

    critical = owner.get("/dashboard/critical").json()
    item = next(i for i in critical["items"] if i["id"] == p1["id"])
    assert "p1" in item["reasons"] and critical["p1_open"] >= 1
    assert critical["stale_days"] == 7

    # Drill-down: department and date filters on the ticket list.
    in_dept = owner.get(
        "/tickets", params={"department_id": finance["id"], "priority": ["P1"], "limit": 100}
    ).json()["items"]
    assert p1["id"] in {x["id"] for x in in_dept}
    old = owner.get(
        "/tickets",
        params={
            "created_to": (datetime.now(UTC) - timedelta(days=7)).isoformat(),
            "limit": 100,
        },
    ).json()["items"]
    assert p1["id"] not in {x["id"] for x in old}


# ------------------------------------------------------------------ who actually worked it
def test_engineer_who_works_or_resolves_becomes_assignee(login: Callable[..., Session]) -> None:
    emp, arjun, kavya, admin = (
        login(EMPLOYEE),
        login(ENGINEER),
        login("kavya.iyer@demo.example.com"),
        login(ADMIN),
    )
    t = _raise(emp, "Hardware", "Mouse double-clicks")
    # Force a known starting assignee, then let the other Desktop Support engineer do the work.
    admin.post(f"/tickets/{t['id']}/assign", json={"assignee_id": kavya.user["id"]})
    admin.post(f"/tickets/{t['id']}/comments", json={"body": "Manager watching this one."})
    assert admin.get(f"/tickets/{t['id']}").json()["assignee"]["id"] == kavya.user["id"]

    arjun.post(f"/tickets/{t['id']}/comments", json={"body": "I will check the mouse."})
    after_reply = emp.get(f"/tickets/{t['id']}").json()
    assert after_reply["assignee"]["full_name"] == "Arjun Mehta"
    bell = kavya.get("/notifications").json()
    items = bell["items"] if isinstance(bell, dict) else bell
    assert any("taken over by Arjun Mehta" in n["title"] for n in items)

    # Kavya resolves in the end: the resolver is the assignee everywhere.
    kavya.post(f"/tickets/{t['id']}/resolve", json={"resolution_notes": "Replaced the mouse."})
    assert emp.get(f"/tickets/{t['id']}").json()["assignee"]["full_name"] == "Kavya Iyer"
    history = admin.get(f"/tickets/{t['id']}/history").json()
    assert sum(1 for h in history if h["event"] == "assigned") >= 3


class ReplyLlm:
    name, model = "scripted", "scripted-reply-model"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(
        self, system: str, user: str, *, schema: dict[str, Any] | None, params: dict[str, Any]
    ) -> LlmResult:
        self.prompts.append(user)
        text = "Hi Karthik, please restart the laptop and tell me if the fan is still loud."
        return LlmResult(json.dumps({"text": text}), self.name, self.model, Usage(60, 20))

    def stream(self, *a: Any, **k: Any) -> Iterator[str]:  # pragma: no cover - unused
        yield ""


def test_ai_reply_suggestion_is_draft_only_and_skips_internal_notes(
    login: Callable[..., Session],
) -> None:
    emp, eng = login(EMPLOYEE), login(ENGINEER)
    t = _raise(emp, "Hardware", "Fan noise again")
    eng.post(f"/tickets/{t['id']}/comments", json={"body": "SECRET-NOTE-123", "is_internal": True})
    assert_error(
        eng.post(f"/tickets/{t['id']}/reply-suggestion", json={"kind": "reply"}),
        503,
        "ai_not_configured",
    )
    fake = ReplyLlm()
    set_gateway_override(LlmGateway([fake]))
    try:
        out = eng.post(f"/tickets/{t['id']}/reply-suggestion", json={"kind": "resolution"})
    finally:
        set_gateway_override(None)
    assert out.status_code == 200, out.text
    assert out.json() == {
        "kind": "resolution",
        "text": "Hi Karthik, please restart the laptop and tell me if the fan is still loud.",
        "ai_generated": True,
    }
    assert fake.prompts and "SECRET-NOTE-123" not in fake.prompts[0]
    # Nothing was posted.
    comments = eng.get(f"/tickets/{t['id']}").json()["comments"]
    assert [c["body"] for c in comments] == ["SECRET-NOTE-123"]
    assert_error(emp.post(f"/tickets/{t['id']}/reply-suggestion", json={}), 403)
