"""Administration, RBAC coverage, dashboard, export, audit and integration states."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from tests.api.conftest import ADMIN, EMPLOYEE, ENGINEER, Session, assert_error

pytestmark = pytest.mark.db

PUBLIC = {
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/password-reset/request"),
    ("POST", "/api/v1/auth/password-reset/confirm"),
    ("POST", "/api/v1/auth/invitations/accept"),
    ("GET", "/api/v1/health"),
    ("GET", "/api/v1/health/ready"),
}


def test_every_non_public_route_requires_authentication(
    make_client: Callable[[], TestClient],
) -> None:
    client = make_client()
    checked = 0
    for path, item in client.app.openapi()["paths"].items():  # type: ignore[attr-defined]
        for method in (m.upper() for m in item if m in {"get", "post", "put", "patch", "delete"}):
            if (method, path) in PUBLIC:
                continue
            url = path
            for name in (
                "ticket_id",
                "attachment_id",
                "user_id",
                "role_id",
                "session_id",
                "category_id",
            ):
                url = url.replace("{" + name + "}", "00000000-0000-0000-0000-000000000000")
            url = url.replace("{key}", "gemini")
            resp = client.request(method, url)
            assert resp.status_code == 401, f"{method} {path} -> {resp.status_code}"
            checked += 1
    assert checked >= 45


def test_employee_is_denied_admin_and_staff_endpoints(login: Callable[..., Session]) -> None:
    emp = login(EMPLOYEE)
    for path in (
        "/users",
        "/roles",
        "/permissions",
        "/audit-logs",
        "/dashboard/summary",
        "/dashboard/workload",
        "/admin/sla-policies",
        "/admin/integrations",
        "/analytics/export?format=csv",
    ):
        assert_error(emp.get(path), 403, "forbidden")
    assert emp.get("/departments").status_code == 200


def test_engineer_has_queues_but_no_dashboard_or_admin(login: Callable[..., Session]) -> None:
    eng = login(ENGINEER)
    assert eng.get("/tickets/queues").status_code == 200
    assert_error(eng.get("/dashboard/summary"), 403)  # management portal only
    assert_error(eng.get("/part-requests"), 403)  # approvals belong to IT Manager / Owner
    assert_error(eng.get("/users"), 403)
    assert_error(eng.put("/admin/sla-policies", json=[]), 403)


def test_dashboard_shapes_and_synthetic_flag(login: Callable[..., Session]) -> None:
    admin = login(ADMIN)
    summary = admin.get("/dashboard/summary", params={"range": "30d"}).json()
    assert summary["contains_synthetic"] is True
    for key in (
        "total",
        "open",
        "resolved",
        "avg_resolution_hours",
        "sla_compliance",
        "satisfaction",
    ):
        assert set(summary[key]) == {"value", "previous", "unit"}
    assert 0 <= summary["sla_compliance"]["value"] <= 100
    trends = admin.get("/dashboard/trends", params={"range": "7d"}).json()
    assert len(trends) == 7 and all(set(t) == {"date", "created", "resolved"} for t in trends)
    cats = admin.get("/dashboard/categories").json()
    assert abs(sum(c["share"] for c in cats) - 1) < 0.01
    workload = admin.get("/dashboard/workload").json()
    assert {"engineer", "group"} == {w["kind"] for w in workload}
    assert_error(admin.get("/dashboard/summary", params={"range": "1y"}), 422)


def test_csv_export_escapes_formulas(login: Callable[..., Session]) -> None:
    emp, admin = login(EMPLOYEE), login(ADMIN)
    emp.post(
        "/tickets",
        json={"title": '=HYPERLINK("http://evil")', "description": "Formula injection attempt"},
    )
    resp = admin.get("/analytics/export", params={"format": "csv", "range": "7d"})
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    lines = [line for line in resp.text.splitlines() if not line.startswith("#")]
    rows = list(csv.DictReader(io.StringIO("\n".join(lines))))
    titles = [r["title"] for r in rows]
    assert '\'=HYPERLINK("http://evil")' in titles and not any(t.startswith("=") for t in titles)


def test_sla_policy_admin(login: Callable[..., Session]) -> None:
    admin = login(ADMIN)
    current = admin.get("/admin/sla-policies").json()
    assert [p["priority"] for p in current] == ["P1", "P2", "P3", "P4"]
    assert_error(admin.put("/admin/sla-policies", json=current[:3]), 422)
    bad = [dict(p) for p in current]
    bad[0]["response_minutes"] = bad[0]["resolution_minutes"] + 1
    assert_error(admin.put("/admin/sla-policies", json=bad), 422)
    new = [dict(p) for p in current]
    new[3]["resolution_minutes"] += 60
    saved = admin.put("/admin/sla-policies", json=new).json()
    assert saved[3]["resolution_minutes"] == current[3]["resolution_minutes"] + 60
    assert admin.put("/admin/sla-policies", json=current).status_code == 200


def test_category_admin(login: Callable[..., Session]) -> None:
    admin = login(ADMIN)
    hw = next(c for c in admin.get("/ticket-categories").json() if c["name"] == "Hardware")
    sub = admin.post("/admin/categories", json={"name": "Docking station", "parent_id": hw["id"]})
    assert sub.status_code == 201
    assert_error(
        admin.post("/admin/categories", json={"name": "Docking station", "parent_id": hw["id"]}),
        409,
    )
    assert_error(
        admin.post("/admin/categories", json={"name": "Nested", "parent_id": sub.json()["id"]}), 422
    )
    off = admin.patch(
        f"/admin/categories/{sub.json()['id']}",
        json={"name": "Docking station", "is_active": False},
    )
    assert off.status_code == 200 and off.json()["is_active"] is False
    # Admins still see the inactive subcategory, flagged, so they can turn it back on.
    admin_hw = next(c for c in admin.get("/ticket-categories").json() if c["id"] == hw["id"])
    dock = next(s for s in admin_hw["subcategories"] if s["name"] == "Docking station")
    assert dock["is_active"] is False
    emp_view = login(EMPLOYEE).get("/ticket-categories").json()
    assert all(s["is_active"] for c in emp_view for s in c["subcategories"])
    assert "Docking station" not in [s["name"] for c in emp_view for s in c["subcategories"]]


def test_roles_and_users_admin(login: Callable[..., Session]) -> None:
    admin = login(ADMIN)
    roles = admin.get("/roles").json()
    employee_role = next(r for r in roles if r["key"] == "employee")
    assert employee_role["is_system"] and "ticket.create" in employee_role["permissions"]
    assert len(admin.get("/permissions").json()) == 25
    fields = {k: employee_role[k] for k in ("key", "name", "description", "permissions")}
    rename = {**fields, "name": "Staff"}
    assert_error(admin.put(f"/roles/{employee_role['id']}", json=rename), 403, "system_role")
    shrink = {**fields, "permissions": ["ticket.create"]}
    assert_error(admin.put(f"/roles/{employee_role['id']}", json=shrink), 403, "system_role")
    created = admin.post(
        "/roles",
        json={
            "key": "it_manager",
            "name": "IT Manager",
            "permissions": ["dashboard.view", "analytics.view"],
        },
    )
    assert created.status_code == 201
    assert_error(
        admin.post("/roles", json={"key": "it_manager", "name": "Dup", "permissions": []}), 409
    )
    assert_error(
        admin.post(
            "/roles", json={"key": "bad_perm", "name": "Bad", "permissions": ["root.everything"]}
        ),
        422,
    )

    me = admin.user["id"]
    assert_error(admin.patch(f"/users/{me}", json={"role_keys": ["employee"]}), 409, "self_lockout")
    assert_error(admin.patch(f"/users/{me}", json={"status": "disabled"}), 409, "self_lockout")
    page = admin.get("/users", params={"role": "it_engineer", "limit": 3}).json()
    assert len(page["items"]) == 3 and page["next_cursor"]
    nxt = admin.get(
        "/users", params={"role": "it_engineer", "limit": 3, "cursor": page["next_cursor"]}
    ).json()
    assert not {u["id"] for u in nxt["items"]} & {u["id"] for u in page["items"]}

    victim = login(EMPLOYEE)
    disabled = admin.patch(f"/users/{victim.user['id']}", json={"status": "disabled"})
    assert disabled.status_code == 200 and disabled.json()["status"] == "disabled"
    assert_error(victim.get("/auth/me"), 401)
    assert (
        admin.patch(f"/users/{victim.user['id']}", json={"status": "active"}).json()["status"]
        == "active"
    )


def test_departments(login: Callable[..., Session]) -> None:
    admin = login(ADMIN)
    assert admin.post("/departments", json={"name": "Procurement"}).status_code == 201
    assert_error(admin.post("/departments", json={"name": "Procurement"}), 409)
    assert "Procurement" in [d["name"] for d in login(EMPLOYEE).get("/departments").json()]


def test_integrations_report_not_configured_without_keys(login: Callable[..., Session]) -> None:
    admin = login(ADMIN)
    states = {i["key"]: i for i in admin.get("/admin/integrations").json()}
    assert (
        states["gemini"]["status"] == "not_configured"
        and "GEMINI_API_KEY" in states["gemini"]["detail"]
    )
    assert states["smtp"]["status"] == "not_configured"
    # Embeddings are optional: off means keyword-only search, with setup steps shown.
    assert states["embeddings"]["status"] == "not_configured"
    assert "EMBEDDINGS_ENABLED" in states["embeddings"]["detail"]
    assert states["simulated_env"]["status"] == "configured"
    assert "simulated" in states["simulated_env"]["detail"].lower()
    tested = admin.post("/admin/integrations/gemini/test").json()
    assert tested["status"] == "not_configured" and tested["last_checked_at"]
    assert_error(admin.post("/admin/integrations/unknown/test"), 404)
    # Details may name the variable to set, never contain a key value.
    assert all(
        not re.search(r"\bkey\b", (i["detail"] or "").lower()) or "GEMINI_API_KEY" in i["detail"]
        for i in states.values()
    )


def test_audit_log_filters_and_pagination(login: Callable[..., Session]) -> None:
    admin = login(ADMIN)
    page = admin.get("/audit-logs", params={"action": "auth.", "limit": 2}).json()
    assert len(page["items"]) == 2 and all(i["action"].startswith("auth.") for i in page["items"])
    assert page["items"][0]["request_id"] and page["items"][0]["ip_address"]
    nxt = admin.get(
        "/audit-logs", params={"action": "auth.", "limit": 2, "cursor": page["next_cursor"]}
    ).json()
    assert page["items"][-1]["created_at"] >= nxt["items"][0]["created_at"]


def test_notifications_mark_read(login: Callable[..., Session]) -> None:
    eng = login(ENGINEER)
    login(EMPLOYEE).post(
        "/tickets",
        json={
            "title": "Keyboard missing keys",
            "description": "Several keys do not work",
            "category_id": next(
                c["id"] for c in eng.get("/ticket-categories").json() if c["name"] == "Hardware"
            ),
        },
    )
    data = eng.get("/notifications", params={"unread": True}).json()
    assert data["unread_count"] >= 1
    first = data["items"][0]["id"]
    assert eng.post("/notifications/read", json={"ids": [first]}).status_code == 204
    assert eng.get("/notifications").json()["unread_count"] == data["unread_count"] - 1
    assert eng.post("/notifications/read", json={}).status_code == 204
    assert eng.get("/notifications").json()["unread_count"] == 0


def test_security_headers_and_error_shape(make_client: Callable[[], TestClient]) -> None:
    client = make_client()
    resp = client.get("/api/v1/tickets")
    assert (
        resp.headers["x-content-type-options"] == "nosniff"
        and resp.headers["x-frame-options"] == "DENY"
    )
    assert "default-src 'none'" in resp.headers["content-security-policy"]
    assert_error(client.get("/api/v1/does-not-exist"), 404, "not_found")
