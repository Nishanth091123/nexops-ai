"""Liveness and readiness probes (docs/api/openapi.yaml: health, readiness)."""

from __future__ import annotations

from typing import Literal

import redis
from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import text

from nexops.core.config import get_settings
from nexops.db.session import get_engine

router = APIRouter(tags=["Platform"])

CheckResult = Literal["ok", "error", "not_configured"]


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, CheckResult]


def _check_database() -> CheckResult:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        return "error"
    return "ok"


def _check_redis() -> CheckResult:
    try:
        client = redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=2)
        client.ping()
    except Exception:
        return "error"
    return "ok"


@router.get("/health", operation_id="health")
def health() -> Health:
    return Health()


@router.get("/health/ready", operation_id="readiness", responses={503: {"model": Readiness}})
def readiness(response: Response) -> Readiness:
    checks: dict[str, CheckResult] = {"database": _check_database(), "redis": _check_redis()}
    ready = all(result != "error" for result in checks.values())
    if not ready:
        response.status_code = 503
    return Readiness(status="ready" if ready else "not_ready", checks=checks)
