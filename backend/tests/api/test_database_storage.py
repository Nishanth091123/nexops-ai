"""Day 7: STORAGE_BACKEND=database keeps uploads and models alive on hosts with a wiped disk.

Render's free plan loses the local disk on every restart or deploy. These tests delete the local
files, as a restart would, and check that they come back from ``stored_blobs`` with their
checksums verified, and that a tampered database copy is refused rather than served.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, update

from tests.api.conftest import EMPLOYEE, ENGINEER, Session, assert_error

pytestmark = pytest.mark.db

PNG = b"\x89PNG\r\n\x1a\n" + b"\x01" * 80


def _db() -> Any:
    from nexops.db.session import get_sessionmaker

    return get_sessionmaker()()


@pytest.fixture
def db_storage(api_database: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from nexops.core.config import get_settings

    monkeypatch.setenv("STORAGE_BACKEND", "database")
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


def test_attachment_survives_a_wiped_disk(db_storage: None, login: Callable[..., Session]) -> None:
    from nexops.core.blobs import StoredBlob
    from nexops.core.config import get_settings

    emp, eng = login(EMPLOYEE), login(ENGINEER)
    cat = next(c for c in emp.get("/ticket-categories").json() if c["name"] == "Hardware")
    t = emp.post(
        "/tickets",
        json={
            "title": "Screen flickers",
            "description": "Since this morning.",
            "category_id": cat["id"],
            "subcategory_id": cat["subcategories"][0]["id"],
        },
    ).json()
    up = emp.post(f"/tickets/{t['id']}/attachments", files={"file": ("s.png", PNG, "image/png")})
    assert up.status_code == 201, up.text

    root = Path(get_settings().storage_dir)
    shutil.rmtree(root / "tickets" / t["id"])  # what a restart on the free plan does

    dl = eng.get(f"/tickets/{t['id']}/attachments/{up.json()['id']}")
    assert dl.status_code == 200 and dl.content == PNG
    assert (root / "tickets" / t["id"]).is_dir()

    # A database copy whose bytes no longer match its checksum is never written to disk.
    shutil.rmtree(root / "tickets" / t["id"])
    with _db() as db:
        key = db.scalar(select(StoredBlob.key).where(StoredBlob.key.like(f"tickets/{t['id']}/%")))
        db.execute(update(StoredBlob).where(StoredBlob.key == key).values(data=b"tampered"))
        db.commit()
    gone = eng.get(f"/tickets/{t['id']}/attachments/{up.json()['id']}")
    assert_error(gone, 404)
    assert not (root / "tickets" / t["id"]).exists()


def test_attachment_not_copied_with_local_backend(login: Callable[..., Session]) -> None:
    from nexops.core.blobs import StoredBlob

    emp = login(EMPLOYEE)
    t = emp.get("/tickets").json()["items"][0]
    with _db() as db:
        before = set(db.scalars(select(StoredBlob.key)).all())
    up = emp.post(f"/tickets/{t['id']}/attachments", files={"file": ("l.png", PNG, "image/png")})
    assert up.status_code == 201, up.text
    with _db() as db:
        assert set(db.scalars(select(StoredBlob.key)).all()) == before


def test_models_survive_a_wiped_disk(
    db_storage: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nexops.ai_platform.models import IncidentPrediction, ModelVersion
    from nexops.core.config import get_settings
    from nexops.ml import registry, train

    monkeypatch.setenv("MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "off")
    get_settings.cache_clear()
    registry.clear_cache()
    try:
        train.run(days=60, per_day=15, seed=5, report=tmp_path / "report.md")
        shutil.rmtree(tmp_path / "models")
        registry.clear_cache()
        with _db() as db:
            for name in (registry.SLA_MODEL, registry.CLASSIFIER_MODEL):
                loaded = registry.production(db, name)
                assert loaded is not None, f"{name} was not restored from the database"
    finally:
        with _db() as db:
            db.execute(update(ModelVersion).values(stage="archived"))
            db.execute(IncidentPrediction.__table__.delete())
            db.commit()
        registry.clear_cache()
