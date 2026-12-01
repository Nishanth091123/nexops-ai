"""Shared test fixtures.

Database tests run against a real PostgreSQL + pgvector instance (never mocks), using the
``TEST_DATABASE_URL`` environment variable. In CI it comes from a service container; locally:
``docker compose up -d postgres`` then the default below works.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

DEFAULT_TEST_URL = "postgresql+psycopg://nexops:nexops@localhost:5432/nexops_test"


def _test_url() -> str:
    return os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL)


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """Create a fresh, empty test database for the session and drop it afterwards."""
    url = make_url(_test_url())
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    db_name = url.database
    assert db_name and db_name.endswith("_test"), "refusing to use a non-test database"
    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    except Exception as exc:  # pragma: no cover - environment problem, not a test failure
        if (
            os.environ.get("REQUIRE_DB") == "1"
        ):  # CI sets this so db tests can never be skipped silently
            raise
        pytest.skip(f"PostgreSQL not reachable for db tests: {exc}")
    yield url.render_as_string(hide_password=False)
    with admin_engine.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
    admin_engine.dispose()


@pytest.fixture
def engine(database_url: str) -> Iterator[Engine]:
    eng = create_engine(database_url)
    yield eng
    eng.dispose()
