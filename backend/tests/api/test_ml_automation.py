"""Day 5: trained ML models in the app, and approval-gated automation, end to end over HTTP.

Real PostgreSQL and Redis, real scikit-learn/XGBoost training (on a small synthetic set), real
workflow executions against the simulated environment. No mocks.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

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
KARTHIK = EMPLOYEE  # starts locked in the simulated directory


def _db() -> Any:
    from nexops.db.session import get_sessionmaker

    return get_sessionmaker()()


# ------------------------------------------------------------------ ML


@pytest.fixture
def trained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, api_database: str
) -> Iterator[list[Any]]:
    """Train both models into a temporary MODEL_DIR; archive them again afterwards."""
    from nexops.ai_platform.models import IncidentPrediction, ModelVersion
    from nexops.core.config import get_settings
    from nexops.ml import registry, train

    monkeypatch.setenv("MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "off")
    get_settings.cache_clear()
    registry.clear_cache()
    results = train.run(days=90, per_day=20, seed=3, report=tmp_path / "report.md")
    yield results
    with _db() as db:
        db.execute(update(ModelVersion).values(stage="archived"))
        db.execute(IncidentPrediction.__table__.delete())
        db.commit()
    registry.clear_cache()
    monkeypatch.undo()
    get_settings.cache_clear()


def test_without_models_nothing_is_pretended(login: Callable[..., Session]) -> None:
    eng = login(ENGINEER)
    status = eng.get("/ai/status").json()
    assert status["ml_classifier"] is False and status["sla_model"] is False
    risk = login(ADMIN).get("/predictions/sla-risk").json()
    assert_error(eng.get("/predictions/sla-risk"), 403)  # management only
    assert risk == {"model_state": "not_trained", "model": None, "threshold": None, "items": []}
    assert_error(
        eng.post("/ai/tickets/classify", json={"title": "VPN down", "description": "VPN fails"}),
        503,
        "ai_not_configured",
    )


def test_trained_models_power_triage_and_sla_risk(
    login: Callable[..., Session], trained: list[Any], tmp_path: Path
) -> None:
    by_name = {r.name: r for r in trained}
    clf, sla = by_name["ticket_classifier"], by_name["sla_breach"]
    # Promotion gate: both must beat their naive baselines on the held-out (newest) tickets.
    assert clf.promoted and clf.metrics["priority_macro_f1"] > clf.baseline["priority_macro_f1"]
    assert sla.promoted and sla.metrics["roc_auc"] >= sla.baseline["roc_auc"] + 0.02
    report = (tmp_path / "report.md").read_text()
    assert "All data is synthetic" in report and "Baseline" in report

    eng, emp, admin = login(ENGINEER), login(EMPLOYEE), login(ADMIN)
    status = eng.get("/ai/status").json()
    assert status["ml_classifier"] and status["sla_model"] and not status["llm_configured"]

    models = admin.get("/predictions/models").json()
    prod = {m["name"]: m for m in models if m["stage"] == "production"}
    assert set(prod) == {"ticket_classifier", "sla_breach"}
    assert "artifact_uri" not in prod["sla_breach"] and prod["sla_breach"]["baseline_metrics"]
    assert prod["sla_breach"]["training_data"].startswith("synthetic")
    assert_error(emp.get("/predictions/models"), 403)

    # ML-only triage: works without any LLM and says where the answer came from.
    preview = emp.post(
        "/ai/tickets/classify",
        json={
            "title": "VPN disconnects every few minutes",
            "description": "The VPN client drops the connection when working from home.",
        },
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["sources"]["llm"] is None and body["sources"]["ml"]["model"].startswith(
        "ticket_classifier v"
    )
    assert any("trained on synthetic tickets" in r for r in body["reasons"])
    assert 0 <= body["confidence"] <= 1

    # SLA risk: only admins may force a re-score; analysts read the ranked list.
    assert_error(eng.post("/predictions/sla-risk/rescore"), 403)
    rescored = admin.post("/predictions/sla-risk/rescore").json()
    assert rescored["model_state"] == "ready" and rescored["scored"] > 0
    risk = admin.get("/predictions/sla-risk", params={"limit": 50}).json()
    assert risk["model_state"] == "ready" and risk["model"]["name"] == "sla_breach"
    scores = [i["score"] for i in risk["items"]]
    assert scores == sorted(scores, reverse=True) and all(0 <= s <= 1 for s in scores)
    top = risk["items"][0]
    assert top["label"] == ("at_risk" if top["score"] >= risk["threshold"] else "ok")
    assert top["top_features"] and all("feature" in f for f in top["top_features"])
    assert_error(emp.get("/predictions/sla-risk"), 403)

    # Staff see the score on the ticket; the requester (an employee) does not.
    ticket_id = top["ticket"]["id"]
    detail = admin.get(f"/tickets/{ticket_id}").json()
    assert detail["sla_risk_score"] == top["score"]
    assert detail["sla_risk"]["model_version"].startswith("sla_breach v")
    listed = eng.get("/tickets", params={"limit": 100}).json()["items"]
    assert any(t["sla_risk_score"] is not None for t in listed)
    own = emp.get("/tickets", params={"limit": 100}).json()["items"]
    assert all(t["sla_risk_score"] is None for t in own)


def test_new_tickets_are_auto_routed_from_their_text(
    trained: list[Any], login: Callable[..., Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No category chosen: the trained classifier picks category, team and engineer, labelled."""
    from nexops.core.config import get_settings

    emp, admin = login(EMPLOYEE), login(ADMIN)
    cats = {c["name"]: c for c in admin.get("/ticket-categories").json()}
    t = emp.post(
        "/tickets",
        json={
            "title": "Printer is jammed",
            "description": "The office printer jams on every page and shows a paper jam error.",
        },
    ).json()
    assert t["category"]["name"] == "Hardware"
    assert t["category_set_by"] == "auto"
    assert t["assignment_group"]["name"] != "Service Desk"
    expected_groups = {cats["Hardware"]["default_group_id"]} | {
        s["default_group_id"] for s in cats["Hardware"]["subcategories"]
    }
    assert t["assignment_group"]["id"] in expected_groups
    history = admin.get(f"/tickets/{t['id']}/history").json()
    routed = next(h for h in history if h["event"] == "auto_routed")
    assert routed["actor_type"] == "ai" and routed["new_value"].startswith("Hardware")
    assert "%" in routed["new_value"]  # the confidence is shown, never hidden
    assert any(h["event"] == "assigned" for h in history)  # a person in that team owns it

    # Staff can correct it; the correction is marked as a human decision.
    fixed = admin.patch(f"/tickets/{t['id']}", json={"category_id": cats["Network"]["id"]})
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["category_set_by"] == "human"

    # A category chosen by the employee is never overridden.
    chosen = emp.post(
        "/tickets",
        json={
            "title": "Printer is jammed",
            "description": "Paper jam again.",
            "category_id": cats["Software"]["id"],
        },
    ).json()
    assert chosen["category"]["name"] == "Software" and chosen["category_set_by"] == "human"

    # Not confident enough: nothing is guessed, the Service Desk triages it.
    monkeypatch.setenv("AUTO_ROUTE_MIN_CONFIDENCE", "0.999")
    get_settings.cache_clear()
    unsure = emp.post(
        "/tickets", json={"title": "Question", "description": "Who do I ask about this?"}
    ).json()
    assert unsure["category"] is None and unsure["category_set_by"] is None
    assert unsure["assignment_group"]["name"] == "Service Desk"

    # Switched off: same as before auto-routing existed.
    monkeypatch.setenv("AUTO_ROUTE_MIN_CONFIDENCE", "0.45")
    monkeypatch.setenv("AUTO_ROUTE", "false")
    get_settings.cache_clear()
    off = emp.post(
        "/tickets", json={"title": "Printer is jammed", "description": "Paper jam on every page."}
    ).json()
    assert off["category"] is None and off["assignment_group"]["name"] == "Service Desk"


def test_tampered_model_file_is_refused(trained: list[Any]) -> None:
    from nexops.core.config import get_settings
    from nexops.ml import registry

    with _db() as db:
        loaded = registry.production(db, registry.SLA_MODEL)
        assert loaded is not None
        rel = (loaded.version.artifact_uri or "").partition("#")[0]
        path = Path(get_settings().model_dir) / rel
        path.write_bytes(path.read_bytes() + b"tampered")
        registry.clear_cache()
        assert registry.production(db, registry.SLA_MODEL) is None


# ------------------------------------------------------------------ automation


def _request(s: Session, key: str, params: dict[str, Any], **extra: Any) -> Any:
    headers = extra.pop("headers", {})
    return s.post(
        "/automation/requests",
        json={"workflow_key": key, "params": params, "justification": "Test request", **extra},
        headers=headers,
    )


def test_catalogue_and_simulated_environment(login: Callable[..., Session]) -> None:
    eng, emp, admin = login(ENGINEER), login(EMPLOYEE), login(ADMIN)
    flows = eng.get("/automation/workflows").json()
    keys = [f["key"] for f in flows]
    assert keys == [
        "check_account_status",
        "unlock_account",
        "reset_password",
        "add_to_group",
        "restart_service",
        "clear_print_queue",
        "disable_account",
    ]
    by_key = {f["key"]: f for f in flows}
    assert by_key["check_account_status"]["requires_approval"] is False
    assert by_key["disable_account"]["approver_permission"] == "automation.configure"
    assert by_key["unlock_account"]["integration"]["status"] == "configured"
    assert "Simulated" in by_key["unlock_account"]["integration"]["name"]
    assert by_key["add_to_group"]["params_schema"]["additionalProperties"] is False
    assert_error(emp.get("/automation/workflows"), 403)

    env = eng.get("/automation/environment").json()
    assert env["simulated"] is True
    karthik = next(a for a in env["accounts"] if a["email"] == KARTHIK)
    assert karthik["locked"] and karthik["failed_sign_ins"] == 5
    assert "domain-admins" not in env["allowed_groups"]
    assert_error(eng.post("/automation/environment/reset"), 403)
    assert admin.post("/automation/environment/reset").json()["hosts"] == 5


def test_params_are_validated_against_the_catalogue(login: Callable[..., Session]) -> None:
    eng = login(ENGINEER)
    assert_error(_request(eng, "run_shell", {"cmd": "rm -rf /"}), 422)
    assert_error(_request(eng, "unlock_account", {"account_email": KARTHIK, "cmd": "x"}), 422)
    assert_error(_request(eng, "unlock_account", {"account_email": "nobody@demo.example.com"}), 422)
    bad_group = {"account_email": KARTHIK, "group": "domain-admins"}
    assert_error(_request(eng, "add_to_group", bad_group), 422)
    assert_error(_request(eng, "restart_service", {"host": "web-01", "service": "sshd"}), 422)
    assert_error(_request(eng, "restart_service", {"host": "web-01; reboot", "service": "x"}), 422)


def test_read_only_workflow_runs_without_approval(login: Callable[..., Session]) -> None:
    eng = login(ENGINEER)
    login(ADMIN).post("/automation/environment/reset")
    resp = _request(eng, "check_account_status", {"account_email": KARTHIK})
    assert resp.status_code == 201, resp.text
    req = resp.json()
    assert req["status"] == "approved" and req["auto_approved"] and req["approver"] is None
    ex = req["execution"]
    assert ex["status"] == "succeeded" and ex["is_simulated"] is True
    assert ex["result"]["locked"] is True and ex["result"]["simulated"] is True
    assert [s["status"] for s in ex["steps"]] == ["succeeded", "succeeded"]


def test_unlock_needs_another_persons_approval(login: Callable[..., Session]) -> None:
    eng, admin, emp = login(ENGINEER), login(ADMIN), login(EMPLOYEE)
    admin.post("/automation/environment/reset")
    ticket = emp.post(
        "/tickets", json={"title": "Account locked", "description": "I cannot sign in at all."}
    ).json()
    resp = _request(eng, "unlock_account", {"account_email": KARTHIK}, ticket_id=ticket["id"])
    assert resp.status_code == 201, resp.text
    req = resp.json()
    assert req["status"] == "pending" and req["execution"] is None
    assert req["can_decide"] is False and req["can_cancel"] is True
    assert req["ticket"]["number"] == ticket["number"]

    # Engineers cannot approve; the admin got a notification and can.
    assert_error(eng.post(f"/automation/requests/{req['id']}/approve", json={}), 403)
    notes = admin.get("/notifications").json()
    assert any(n["link"] == f"/automation/requests/{req['id']}" for n in notes["items"])
    as_admin = admin.get(f"/automation/requests/{req['id']}").json()
    assert as_admin["can_decide"] is True
    approved = admin.post(f"/automation/requests/{req['id']}/approve", json={"comment": "ok"})
    assert approved.status_code == 200, approved.text
    out = approved.json()
    assert out["status"] == "approved" and out["approver"]["id"] == admin.user["id"]
    assert out["execution"]["status"] == "succeeded"
    assert [s["name"] for s in out["execution"]["steps"]][-1] == "Verify account is unlocked"
    env = eng.get("/automation/environment").json()
    assert not next(a for a in env["accounts"] if a["email"] == KARTHIK)["locked"]

    assert_error(admin.post(f"/automation/requests/{req['id']}/approve", json={}), 409)
    history = [h["event"] for h in eng.get(f"/tickets/{ticket['id']}/history").json()]
    assert {"automation_requested", "automation_approved", "automation_executed"} <= set(history)
    own = [h["event"] for h in emp.get(f"/tickets/{ticket['id']}/history").json()]
    assert own and not any(e.startswith("automation_") for e in own)
    audit = admin.get("/audit-logs", params={"action": "automation.", "limit": 100}).json()
    actions = {a["action"] for a in audit["items"]}
    assert {"automation.requested", "automation.approved", "automation.executed"} <= actions
    # Engineers only see their own requests; the employee sees none of this.
    assert all(
        r["requested_by"]["id"] == eng.user["id"]
        for r in eng.get("/automation/requests").json()["items"]
    )
    assert_error(emp.get("/automation/requests"), 403)


def test_no_self_approval_even_for_admins(login: Callable[..., Session]) -> None:
    from nexops.services.workflow_automation.models import ApprovalRequest

    admin = login(ADMIN)
    req = _request(admin, "clear_print_queue", {"printer": "PRN-HQ-2F-01"}).json()
    assert req["can_decide"] is False
    assert_error(admin.post(f"/automation/requests/{req['id']}/approve", json={}), 403)
    # The database refuses it too, whatever the application code does.
    with _db() as db, pytest.raises(IntegrityError):
        db.execute(
            update(ApprovalRequest)
            .where(ApprovalRequest.id == uuid.UUID(req["id"]))
            .values(
                status="approved",
                approver_id=uuid.UUID(admin.user["id"]),
                decided_at=datetime.now(UTC),
            )
        )
        db.flush()
    assert admin.post(f"/automation/requests/{req['id']}/cancel").json()["status"] == "cancelled"


def test_high_risk_needs_an_approver_who_can_configure(login: Callable[..., Session]) -> None:
    admin, eng = login(ADMIN), login(ENGINEER)
    admin.post("/automation/environment/reset")
    role = admin.post(
        "/roles",
        json={
            "key": "automation_approver",
            "name": "Automation approver",
            "permissions": ["automation.request", "automation.approve"],
        },
    )
    assert role.status_code == 201, role.text
    approver_id = login(ENGINEER_2).user["id"]
    admin.patch(f"/users/{approver_id}", json={"role_keys": ["it_engineer", "automation_approver"]})
    try:
        approver = login(ENGINEER_2)
        req = _request(
            eng,
            "disable_account",
            {"account_email": EMPLOYEE_2, "reason": "Suspected compromised account"},
        ).json()
        assert_error(approver.post(f"/automation/requests/{req['id']}/approve", json={}), 403)
        # ...but the same approver can approve a medium-risk request.
        medium = _request(eng, "add_to_group", {"account_email": KARTHIK, "group": "vpn-users"})
        ok = approver.post(f"/automation/requests/{medium.json()['id']}/approve", json={})
        assert ok.status_code == 200 and ok.json()["execution"]["status"] == "succeeded"
        done = admin.post(f"/automation/requests/{req['id']}/approve", json={}).json()
        assert done["execution"]["status"] == "succeeded"
        assert done["execution"]["result"]["disabled"] is True
    finally:
        admin.patch(f"/users/{approver_id}", json={"role_keys": ["it_engineer"]})


def test_failed_execution_can_be_retried(login: Callable[..., Session]) -> None:
    from nexops.services.workflow_automation.models import SimHost

    admin, eng = login(ADMIN), login(ENGINEER)
    admin.post("/automation/environment/reset")
    req = _request(eng, "restart_service", {"host": "legacy-app-02", "service": "legacy-erp"})
    out = admin.post(f"/automation/requests/{req.json()['id']}/approve", json={}).json()
    ex = out["execution"]
    assert ex["status"] == "failed" and "offline" in ex["error_message"]
    assert [s["status"] for s in ex["steps"]] == ["failed", "skipped", "skipped", "skipped"]
    assert ex["can_retry"] is True
    assert_error(eng.post(f"/automation/executions/{ex['id']}/retry"), 403)

    again = admin.post(f"/automation/executions/{ex['id']}/retry")
    assert again.status_code == 202 and again.json()["attempt"] == 2
    assert again.json()["status"] == "failed"
    assert_error(admin.post(f"/automation/executions/{ex['id']}/retry"), 409)  # not the latest

    with _db() as db:  # someone brings the (simulated) host back
        db.execute(update(SimHost).where(SimHost.name == "legacy-app-02").values(online=True))
        db.commit()
    third = admin.post(f"/automation/executions/{again.json()['id']}/retry").json()
    assert third["attempt"] == 3 and third["status"] == "succeeded"
    listed = eng.get("/automation/executions").json()["items"]
    assert [e["attempt"] for e in listed if e["approval_request_id"] == out["id"]] == [3, 2, 1]
    assert eng.get(f"/automation/executions/{ex['id']}").json()["can_retry"] is False


def test_reject_cancel_expiry_idempotency_and_disable(login: Callable[..., Session]) -> None:
    from nexops.services.workflow_automation.models import ApprovalRequest
    from nexops.services.workflow_automation.service import expire_pending

    admin, eng = login(ADMIN), login(ENGINEER)
    params = {"printer": "PRN-BLR-3F-02"}

    first = _request(eng, "clear_print_queue", params, headers={"Idempotency-Key": "abc-1"})
    second = _request(eng, "clear_print_queue", params, headers={"Idempotency-Key": "abc-1"})
    assert first.status_code == 201 and second.status_code == 200
    assert first.json()["id"] == second.json()["id"]

    assert_error(admin.post(f"/automation/requests/{first.json()['id']}/reject", json={}), 422)
    rejected = admin.post(
        f"/automation/requests/{first.json()['id']}/reject", json={"comment": "Not needed"}
    ).json()
    assert rejected["status"] == "rejected" and rejected["decision_comment"] == "Not needed"
    assert rejected["execution"] is None

    other = _request(eng, "clear_print_queue", params).json()
    assert_error(admin.post(f"/automation/requests/{other['id']}/cancel"), 403)
    assert eng.post(f"/automation/requests/{other['id']}/cancel").json()["status"] == "cancelled"

    stale = _request(eng, "clear_print_queue", params).json()
    with _db() as db:
        db.execute(
            update(ApprovalRequest)
            .where(ApprovalRequest.id == uuid.UUID(stale["id"]))
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        db.commit()
        assert expire_pending(db) >= 1
    assert eng.get(f"/automation/requests/{stale['id']}").json()["status"] == "expired"
    assert_error(admin.post(f"/automation/requests/{stale['id']}/approve", json={}), 409)

    wf = next(
        f for f in admin.get("/automation/workflows").json() if f["key"] == "clear_print_queue"
    )
    assert_error(eng.patch(f"/automation/workflows/{wf['id']}", json={"enabled": False}), 403)
    assert (
        admin.patch(f"/automation/workflows/{wf['id']}", json={"enabled": False}).json()["enabled"]
        is False
    )
    assert_error(_request(eng, "clear_print_queue", params), 409)
    admin.patch(f"/automation/workflows/{wf['id']}", json={"enabled": True})


def test_copilot_message_must_belong_to_the_requester(login: Callable[..., Session]) -> None:
    from nexops.ai_platform.models import AiConversation, AiMessage
    from nexops.modules.identity.infrastructure.models import User

    admin, eng = login(ADMIN), login(ENGINEER)
    with _db() as db:
        admin_id = uuid.UUID(admin.user["id"])
        tenant_id = db.scalar(select(User.tenant_id).where(User.id == admin_id))
        convo = AiConversation(tenant_id=tenant_id, user_id=admin_id, title="Admin chat")
        db.add(convo)
        db.flush()
        msg = AiMessage(
            tenant_id=convo.tenant_id, conversation_id=convo.id, role="assistant", content="Hi"
        )
        db.add(msg)
        db.commit()
        msg_id = str(msg.id)
    resp = _request(
        eng, "check_account_status", {"account_email": KARTHIK}, copilot_message_id=msg_id
    )
    assert_error(resp, 422)
    mine = _request(
        admin, "check_account_status", {"account_email": KARTHIK}, copilot_message_id=msg_id
    )
    assert mine.status_code == 201 and mine.json()["requested_via"] == "copilot"
