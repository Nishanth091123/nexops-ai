"""Database copies of files, for hosts whose local disk is wiped on every restart.

With ``STORAGE_BACKEND=database`` (Render free plan) every uploaded file and trained model
artifact is also written to ``stored_blobs``. When a file is needed and missing on disk, it is
restored from there first; callers then read it from disk exactly as before, so checksum checks
(models) and access checks (attachments) are unchanged.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

import structlog
from sqlalchemy import DateTime, Integer, LargeBinary, String, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, mapped_column

from nexops.core.config import get_settings
from nexops.db.base import Base

log = structlog.get_logger(__name__)


class StoredBlob(Base):
    __tablename__ = "stored_blobs"

    key: Mapped[str] = mapped_column(String(300), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


def enabled() -> bool:
    return get_settings().storage_backend == "database"


def save(key: str, data: bytes) -> None:
    """Keep a copy of ``data`` under ``key`` (no-op unless the database backend is on)."""
    if not enabled():
        return
    from nexops.db.session import get_sessionmaker

    digest = hashlib.sha256(data).hexdigest()
    stmt = insert(StoredBlob).values(key=key, data=data, sha256=digest, size_bytes=len(data))
    stmt = stmt.on_conflict_do_update(
        index_elements=[StoredBlob.key],
        set_={"data": data, "sha256": digest, "size_bytes": len(data)},
    )
    with get_sessionmaker()() as db:
        db.execute(stmt)
        db.commit()


def ensure_local(key: str, path: Path) -> bool:
    """Make sure ``path`` exists, restoring it from the database copy if needed."""
    if path.is_file():
        return True
    if not enabled():
        return False
    from nexops.db.session import get_sessionmaker

    with get_sessionmaker()() as db:
        row = db.scalar(select(StoredBlob).where(StoredBlob.key == key))
    if row is None:
        return False
    if hashlib.sha256(row.data).hexdigest() != row.sha256:
        log.error("stored_blob_checksum_mismatch", key=key)
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(row.data)
    log.info("stored_blob_restored", key=key, size=row.size_bytes)
    return True
