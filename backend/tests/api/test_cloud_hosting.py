"""Single-instance cloud hosting (Render free plan behind a Cloudflare Pages proxy).

The edge secret keeps the API from being called around the proxy, the Owner start-up step
creates the account once and never resets it, and the in-process scheduler runs the periodic
jobs without a Celery beat process.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.api.conftest import ADMIN, DEMO_PASSWORD

pytestmark = pytest.mark.db

SECRET = "edge-secret-for-tests-0123456789abcdef"  # gitleaks:allow (test-only value)


@pytest.fixture
def edge_client(api_database: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from nexops.core.config import get_settings
    from nexops.main import create_app

    monkeypatch.setenv("EDGE_SECRET", SECRET)
    get_settings.cache_clear()
    yield TestClient(create_app(), client=("203.0.113.9", 50000))
    monkeypatch.undo()
    get_settings.cache_clear()


def test_edge_secret_is_required_except_for_health(edge_client: TestClient) -> None:
    login = {"email": ADMIN, "password": DEMO_PASSWORD}
    # Health stays open so the host can probe it.
    assert edge_client.get("/api/v1/health").status_code == 200
    direct = edge_client.post("/api/v1/auth/login", json=login)
    assert direct.status_code == 403
    assert direct.json()["error"]["code"] == "forbidden"
    wrong = edge_client.post("/api/v1/auth/login", json=login, headers={"X-Edge-Secret": "nope"})
    assert wrong.status_code == 403
    ok = edge_client.post("/api/v1/auth/login", json=login, headers={"X-Edge-Secret": SECRET})
    assert ok.status_code == 200, ok.text


def test_production_needs_a_long_edge_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexops.core.config import Settings

    monkeypatch.setenv("EDGE_SECRET", "short")
    assert "EDGE_SECRET must be at least 32 characters" in Settings().validate_for_production()


def test_owner_start_up_step_creates_once_and_never_resets(
    api_database: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from nexops import owner
    from nexops.core.config import get_settings
    from nexops.db.session import get_sessionmaker
    from nexops.modules.identity.infrastructure.models import User

    email = "cloud.owner@example.com"
    monkeypatch.setenv("OWNER_EMAIL", email)
    monkeypatch.setenv("OWNER_NAME", "Cloud Owner")
    monkeypatch.setenv("OWNER_PASSWORD", "Cloud-Owner#2026-first")
    monkeypatch.setattr("sys.argv", ["owner", "--if-missing"])
    owner.main()
    assert "Owner account created" in capsys.readouterr().out
    with get_sessionmaker()() as db:
        first: Any = db.query(User).filter(User.email == email).one().password_hash

    monkeypatch.setenv("OWNER_PASSWORD", "Another-Password#2026x")
    owner.main()
    assert "already exists" in capsys.readouterr().out
    with get_sessionmaker()() as db:
        assert db.query(User).filter(User.email == email).one().password_hash == first

    monkeypatch.delenv("OWNER_PASSWORD")
    owner.main()
    assert "skipped" in capsys.readouterr().out
    get_settings.cache_clear()


def test_in_process_scheduler_runs_the_periodic_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexops.worker import scheduler

    calls: list[str] = []
    monkeypatch.setattr(
        scheduler,
        "_jobs",
        lambda: [
            ("ok", 0.0, lambda: calls.append("ok")),
            ("boom", 0.0, lambda: (_ for _ in ()).throw(RuntimeError("fails"))),
        ],
    )
    monkeypatch.setattr(scheduler._stop, "wait", lambda _t: (time.sleep(0.01), False)[1])
    scheduler.start(first_delay=0.0)
    deadline = time.monotonic() + 5
    while len(calls) < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    monkeypatch.undo()  # restore Event.wait so stop() can end the loop
    scheduler.stop()
    assert len(calls) >= 2  # kept running after the failing job


def test_demo_data_in_production_needs_an_explicit_opt_in(
    api_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nexops import seed
    from nexops.core.config import get_settings

    monkeypatch.setenv("ENVIRONMENT", "production")
    get_settings.cache_clear()
    with pytest.raises(SystemExit, match="ALLOW_DEMO_DATA"):
        seed.run(demo=True, password=DEMO_PASSWORD, days=1, per_day=1, seed=1)
    monkeypatch.setenv("ALLOW_DEMO_DATA", "true")
    get_settings.cache_clear()
    result = seed.run(demo=True, password=DEMO_PASSWORD, days=1, per_day=1, seed=1)
    assert result.created_users == 0  # already seeded: idempotent, nothing duplicated
    monkeypatch.undo()
    get_settings.cache_clear()
