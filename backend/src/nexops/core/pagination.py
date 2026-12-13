"""Opaque keyset cursors: base64url-encoded JSON of the last row's sort key."""

from __future__ import annotations

import base64
import json
from typing import Any

from nexops.core.errors import AppError


def encode_cursor(values: list[Any]) -> str:
    raw = json.dumps(values, default=str, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None, size: int) -> list[Any] | None:
    if not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        values = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, UnicodeDecodeError) as exc:
        raise AppError("The page cursor is not valid.", code="invalid_cursor") from exc
    if not isinstance(values, list) or len(values) != size:
        raise AppError("The page cursor is not valid.", code="invalid_cursor")
    return values
