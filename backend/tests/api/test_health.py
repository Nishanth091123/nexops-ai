"""Health endpoints: liveness never touches dependencies; readiness reports real checks."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from nexops.api import health
from nexops.main import create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def test_liveness(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    uuid.UUID(response.headers["X-Request-ID"])


def test_request_id_is_echoed_only_when_valid(client: TestClient) -> None:
    rid = str(uuid.uuid4())
    assert (
        client.get("/api/v1/health", headers={"X-Request-ID": rid}).headers["X-Request-ID"] == rid
    )
    forged = client.get("/api/v1/health", headers={"X-Request-ID": "x\nfake-log-line"})
    assert forged.headers["X-Request-ID"] != "x\nfake-log-line"


def test_readiness_reports_failure_with_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health, "_check_database", lambda: "error")
    monkeypatch.setattr(health, "_check_redis", lambda: "ok")
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"database": "error", "redis": "ok"},
    }


@pytest.mark.db
def test_readiness_against_real_services(client: TestClient, database_url: str) -> None:
    # database_url only guarantees the server is reachable (or skips locally);
    # readiness itself checks DATABASE_URL and REDIS_URL from settings.
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200, response.json()
    assert response.json()["checks"] == {"database": "ok", "redis": "ok"}
