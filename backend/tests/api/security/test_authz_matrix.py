"""Role x endpoint permission matrix, generated from the routes themselves.

Every route's ``require(...)`` dependency is read from the app, and each demo role is sent to
every route whose permission it lacks: the answer must be 403 before any work happens. A route
without a permission check must be on a reviewed list of routes that check ownership in code,
so a new unprotected route fails this test instead of shipping.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from tests.api.conftest import ADMIN, EMPLOYEE, ENGINEER, Session

pytestmark = pytest.mark.db

ZERO = "00000000-0000-0000-0000-000000000000"

# Routes with no require(): public, or they act only on the caller's own records.
OWN_RECORD_ROUTES = {
    ("GET", "/health"),
    ("GET", "/health/ready"),
    ("POST", "/auth/login"),
    ("POST", "/auth/refresh"),
    ("POST", "/auth/logout"),
    ("GET", "/auth/me"),
    ("PATCH", "/auth/me"),
    ("POST", "/auth/password/change"),
    ("POST", "/auth/password-reset/request"),
    ("POST", "/auth/password-reset/confirm"),
    ("POST", "/auth/invitations/accept"),
    ("GET", "/auth/sessions"),
    ("DELETE", "/auth/sessions/{session_id}"),
    ("GET", "/departments"),
    ("POST", "/tickets/{ticket_id}/escalate"),  # requester or staff, checked in the service
    ("POST", "/tickets/{ticket_id}/reopen"),  # requester only
    ("PUT", "/tickets/{ticket_id}/rating"),  # requester only
    ("GET", "/ticket-categories"),
    ("GET", "/notifications"),
    ("POST", "/notifications/read"),
    ("GET", "/notifications/stream"),
    ("GET", "/ai/status"),
}


def _required(dep: Dependant) -> list[tuple[str, ...]]:
    found: list[tuple[str, ...]] = []
    for sub in dep.dependencies:
        call = sub.call
        if getattr(call, "__name__", "") == "_check" and getattr(call, "__closure__", None):
            for cell in getattr(call, "__closure__", None) or ():
                if isinstance(cell.cell_contents, tuple):
                    found.append(cell.cell_contents)
        found += _required(sub)
    return found


def _routes() -> list[tuple[str, str, list[tuple[str, ...]]]]:
    from nexops.main import ROUTERS

    out = []
    for router in ROUTERS:
        for route in router.routes:
            if isinstance(route, APIRoute):
                for method in sorted(set(route.methods or ()) - {"HEAD"}):
                    out.append((method, route.path, _required(route.dependant)))
    return out


def _url(path: str) -> str:
    url = path.replace("{key}", "gemini")
    while "{" in url:
        start, end = url.index("{"), url.index("}")
        url = url[:start] + ZERO + url[end + 1 :]
    return url


def test_every_route_has_a_permission_check_or_is_reviewed() -> None:
    unprotected = {(m, p) for m, p, req in _routes() if not req}
    assert unprotected <= OWN_RECORD_ROUTES, sorted(unprotected - OWN_RECORD_ROUTES)
    assert len(_routes()) >= 90


@pytest.mark.parametrize("email", [EMPLOYEE, ENGINEER, ADMIN])
def test_roles_are_denied_every_route_they_lack_permission_for(
    login: Callable[..., Session], email: str
) -> None:
    s = login(email)
    perms = set(s.user["permissions"])
    denied: list[str] = []
    for method, path, required in _routes():
        if all(perms & set(any_of) for any_of in required):
            continue
        kwargs: dict[str, Any] = {"json": {}} if method in {"POST", "PUT", "PATCH"} else {}
        resp = s.client.request(method, f"/api/v1{_url(path)}", headers=s.headers, **kwargs)
        assert resp.status_code == 403, f"{email}: {method} {path} -> {resp.status_code}"
        assert resp.json()["error"]["code"] == "forbidden"
        denied.append(f"{method} {path}")
    if email == EMPLOYEE:
        # Employees must be kept out of every admin, audit, analytics and automation route.
        assert len(denied) >= 50, denied
        assert any(d.startswith("POST /automation/requests/") for d in denied)
    elif email == ENGINEER:
        assert "GET /audit-logs" in denied and "GET /users" in denied
        assert "POST /automation/requests/{request_id}/approve" in denied
    else:
        assert denied == []  # the admin role holds every permission
