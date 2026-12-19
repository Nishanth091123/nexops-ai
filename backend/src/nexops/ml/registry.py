"""Model registry: joblib artifacts on disk, one ``model_versions`` row per trained version.

Loading a pickle runs code, so an artifact is only loaded when it sits inside MODEL_DIR and its
SHA-256 matches the checksum recorded at training time.
"""

from __future__ import annotations

import hashlib
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import structlog
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from nexops.ai_platform.models import ModelVersion
from nexops.core import blobs
from nexops.core.config import Settings, get_settings

log = structlog.get_logger(__name__)

SLA_MODEL = "sla_breach"
CLASSIFIER_MODEL = "ticket_classifier"


@dataclass
class LoadedModel:
    version: ModelVersion
    payload: dict[str, Any]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def register(
    db: Session,
    settings: Settings,
    *,
    name: str,
    payload: dict[str, Any],
    metrics: dict[str, Any],
    baseline_metrics: dict[str, Any],
    training_data: str,
    promote: bool,
    mlflow_run_id: str | None,
) -> ModelVersion:
    """Save the artifact and add a version row. ``promote`` makes it the production model."""
    version = (
        db.scalar(select(func.max(ModelVersion.version)).where(ModelVersion.name == name)) or 0
    ) + 1
    rel = Path(name) / f"v{version}" / "model.joblib"
    path = Path(settings.model_dir) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(payload, path)
    blobs.save(f"models/{rel.as_posix()}", path.read_bytes())
    if promote:
        db.execute(
            update(ModelVersion)
            .where(ModelVersion.name == name, ModelVersion.stage == "production")
            .values(stage="archived")
        )
    row = ModelVersion(
        id=uuid.uuid4(),
        name=name,
        version=version,
        stage="production" if promote else "candidate",
        mlflow_run_id=mlflow_run_id,
        artifact_uri=f"{rel.as_posix()}#sha256={_sha256(path)}",
        metrics=metrics,
        baseline_metrics=baseline_metrics,
        training_data=training_data,
        trained_at=datetime.now(UTC),
    )
    db.add(row)
    db.flush()
    _cache.clear()
    return row


_cache: dict[uuid.UUID, LoadedModel] = {}
_lock = threading.Lock()


def production(db: Session, name: str, settings: Settings | None = None) -> LoadedModel | None:
    """The current production model, or None when none is trained (or its file is missing)."""
    settings = settings or get_settings()
    row = db.scalar(
        select(ModelVersion).where(ModelVersion.name == name, ModelVersion.stage == "production")
    )
    if row is None or not row.artifact_uri:
        return None
    with _lock:
        cached = _cache.get(row.id)
        if cached:
            return cached
        rel, _, checksum = row.artifact_uri.partition("#sha256=")
        root = Path(settings.model_dir).resolve()
        path = (root / rel).resolve()
        if path.is_relative_to(root):
            blobs.ensure_local(f"models/{rel}", path)
        if not path.is_relative_to(root) or not path.is_file():
            log.warning("model_artifact_missing", model=name, version=row.version)
            return None
        if _sha256(path) != checksum:
            log.error("model_artifact_checksum_mismatch", model=name, version=row.version)
            return None
        loaded = LoadedModel(row, joblib.load(path))
        db.expunge(row)
        _cache[row.id] = loaded
        return loaded


def clear_cache() -> None:
    _cache.clear()
