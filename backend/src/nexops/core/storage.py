"""File storage for attachments and documents (local disk; ADR 0008 keeps S3/R2 for later).

Uploaded files are stored under random keys, never under the user's filename, and their real
type is detected from the content (magic bytes), not from the name or the client's header.
"""

from __future__ import annotations

import hashlib
import io
import re
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from nexops.core import blobs
from nexops.core.config import Settings
from nexops.core.errors import PayloadTooLarge, UnsupportedMediaType

_CHUNK = 1024 * 1024

# detected kind -> (content type, allowed extensions)
ALLOWED_TYPES: dict[str, tuple[str, tuple[str, ...]]] = {
    "png": ("image/png", (".png",)),
    "jpeg": ("image/jpeg", (".jpg", ".jpeg")),
    "pdf": ("application/pdf", (".pdf",)),
    "text": ("text/plain", (".txt", ".log")),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", (".docx",)),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", (".xlsx",)),
    "zip": ("application/zip", (".zip",)),
}


@dataclass(frozen=True)
class StoredFile:
    storage_key: str
    filename: str
    content_type: str
    size_bytes: int
    sha256: str


def safe_filename(name: str | None) -> str:
    base = (name or "file").replace("\\", "/").split("/")[-1]
    base = re.sub(r"[\x00-\x1f\x7f\"<>|:*?]", "_", base).strip(" .") or "file"
    return base[-255:]


def _detect(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = zf.namelist()
        except zipfile.BadZipFile:
            return None
        if any(n.startswith("word/") for n in names):
            return "docx"
        if any(n.startswith("xl/") for n in names):
            return "xlsx"
        return "zip"
    if b"\x00" not in data:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return None
        return "text"
    return None


class LocalStorage:
    def __init__(self, settings: Settings) -> None:
        self.root = Path(settings.storage_dir).resolve()
        self.max_bytes = settings.max_upload_mb * 1024 * 1024

    def read_limited(self, stream: BinaryIO) -> bytes:
        buf = bytearray()
        while chunk := stream.read(_CHUNK):
            buf.extend(chunk)
            if len(buf) > self.max_bytes:
                raise PayloadTooLarge(f"Files can be at most {self.max_bytes // (1024 * 1024)} MB.")
        return bytes(buf)

    def save(
        self,
        stream: BinaryIO,
        filename: str | None,
        *,
        prefix: str,
        allowed: dict[str, tuple[str, tuple[str, ...]]] | None = None,
    ) -> StoredFile:
        data = self.read_limited(stream)
        if not data:
            raise UnsupportedMediaType("The file is empty.", code="empty_file")
        name = safe_filename(filename)
        kind = _detect(data)
        ext = Path(name).suffix.lower()
        types = allowed or ALLOWED_TYPES
        if kind is None or kind not in types or ext not in types[kind][1]:
            names = sorted({e.lstrip(".").upper() for _, exts in types.values() for e in exts})
            raise UnsupportedMediaType(f"This file type is not allowed. Use {', '.join(names)}.")
        key = f"{prefix}/{uuid.uuid4().hex}"
        path = self.path_for(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        blobs.save(key, data)
        return StoredFile(key, name, types[kind][0], len(data), hashlib.sha256(data).hexdigest())

    def path_for(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("storage key escapes the storage root")
        blobs.ensure_local(key, path)
        return path
