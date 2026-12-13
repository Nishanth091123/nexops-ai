"""API test fixtures: a real, migrated and seeded PostgreSQL database plus Redis (no mocks).

The database ``<TEST_DATABASE_URL db>_api`` is created for the session and dropped afterwards.
Redis uses logical DB 15, flushed before each test so rate limits do not leak between tests.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import redis
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tests.conftest import _test_url

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEMO_PASSWORD = "NexOps-Demo#2026"
ADMIN = "priya.raman@demo.example.com"
ENGINEER = "arjun.mehta@demo.example.com"
ENGINEER_2 = "vikram.singh@demo.example.com"
EMPLOYEE = "karthik.subramanian@demo.example.com"
EMPLOYEE_2 = "lakshmi.narayanan@demo.example.com"
TEST_REDIS = "redis://localhost:6379/15"


def _clear_caches() -> None:
    from nexops.core import events, idempotency, rate_limit
    from nexops.core.config import get_settings
    from nexops.db.session import get_engine, get_sessionmaker

    for fn in (
        get_settings,
        get_engine,
        get_sessionmaker,
        rate_limit._client,
        idempotency._client,
        events._client,
    ):
        fn.cache_clear()
    rate_limit._local.clear()


@pytest.fixture(scope="session")
def api_database(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    url = make_url(_test_url())
    url = url.set(database=f"{url.database}_api")
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{url.database}"'))
        redis.Redis.from_url(TEST_REDIS).ping()
    except Exception as exc:  # pragma: no cover - environment problem
        if os.environ.get("REQUIRE_DB") == "1":
            raise
        pytest.skip(f"PostgreSQL/Redis not reachable for API tests: {exc}")
    rendered = url.render_as_string(hide_password=False)
    tmp = tmp_path_factory.mktemp("nexops")
    saved = {
        k: os.environ.get(k)
        for k in (
            "DATABASE_URL",
            "REDIS_URL",
            "STORAGE_DIR",
            "DEV_MAILBOX_DIR",
            "MAX_UPLOAD_MB",
            "JOBS_EAGER",
            "GEMINI_API_KEY",
            "FALLBACK_LLM_BASE_URL",
            "FALLBACK_LLM_MODEL",
            "EMBEDDINGS_ENABLED",
        )
    }
    os.environ.update(
        DATABASE_URL=rendered,
        REDIS_URL=TEST_REDIS,
        STORAGE_DIR=str(tmp / "storage"),
        DEV_MAILBOX_DIR=str(tmp / "mailbox"),
        MAX_UPLOAD_MB="1",
        # Background jobs run inline so tests see their effects; no AI provider unless a test
        # installs a scripted one (a developer's own .env key must never be used by tests).
        JOBS_EAGER="true",
        GEMINI_API_KEY="",
        FALLBACK_LLM_BASE_URL="",
        FALLBACK_LLM_MODEL="",
        EMBEDDINGS_ENABLED="false",
    )
    _clear_caches()
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", rendered.replace("%", "%%"))
    command.upgrade(cfg, "head")

    from nexops import seed

    seed.run(demo=True, password=DEMO_PASSWORD, days=20, per_day=8, seed=7)
    yield rendered

    from nexops.db.session import get_engine

    get_engine().dispose()
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    _clear_caches()
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture(autouse=True)
def _fresh_rate_limits(api_database: str) -> None:
    from nexops.core import rate_limit

    redis.Redis.from_url(TEST_REDIS).flushdb()
    rate_limit._local.clear()


@pytest.fixture
def make_client(api_database: str) -> Callable[[], TestClient]:
    from nexops.main import create_app

    app = create_app()
    return lambda: TestClient(app, client=("203.0.113.7", 50000))  # TEST-NET-3 address


class Session:
    """A signed-in test user with their own cookie jar."""

    def __init__(self, client: TestClient, email: str, password: str = DEMO_PASSWORD) -> None:
        self.client = client
        resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        self.token: str = body["access_token"]
        self.csrf: str = body["csrf_token"]
        self.user: dict[str, Any] = body["user"]

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def get(self, path: str, **kw: Any) -> Any:
        return self.client.get(f"/api/v1{path}", headers=self.headers, **kw)

    def post(self, path: str, **kw: Any) -> Any:
        headers = {**self.headers, **kw.pop("headers", {})}
        return self.client.post(f"/api/v1{path}", headers=headers, **kw)

    def patch(self, path: str, **kw: Any) -> Any:
        return self.client.patch(f"/api/v1{path}", headers=self.headers, **kw)

    def put(self, path: str, **kw: Any) -> Any:
        return self.client.put(f"/api/v1{path}", headers=self.headers, **kw)

    def delete(self, path: str, **kw: Any) -> Any:
        return self.client.delete(f"/api/v1{path}", headers=self.headers, **kw)


@pytest.fixture
def login(make_client: Callable[[], TestClient]) -> Callable[..., Session]:
    return lambda email, password=DEMO_PASSWORD: Session(make_client(), email, password)


def assert_error(resp: Any, status: int, code: str | None = None) -> dict[str, Any]:
    assert resp.status_code == status, resp.text
    body: dict[str, Any] = resp.json()
    assert set(body) == {"error"}
    assert body["error"]["request_id"] == resp.headers["X-Request-ID"]
    if code:
        assert body["error"]["code"] == code, body
    return body["error"]
