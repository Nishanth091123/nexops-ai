"""Contract checks for docs/api/openapi.yaml, the source of truth for the HTTP API."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from openapi_spec_validator import validate

SPEC_PATH = Path(__file__).resolve().parents[3] / "docs" / "api" / "openapi.yaml"
METHODS = {"get", "post", "put", "patch", "delete"}
PUBLIC_PERMISSION = "public"
SELF = "self"  # any signed-in user, acting on their own records
# /health/ready returns its Readiness body with 503 so operators can see which dependency failed.
NON_ERROR_BODY = {("/health/ready", "get", "503")}


@pytest.fixture(scope="module")
def spec() -> dict[str, Any]:
    with SPEC_PATH.open(encoding="utf-8") as fh:
        loaded: dict[str, Any] = yaml.safe_load(fh)
    return loaded


def _operations(spec: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (path, method, op)
        for path, item in spec["paths"].items()
        for method, op in item.items()
        if method in METHODS
    ]


def test_spec_is_valid_openapi_31(spec: dict[str, Any]) -> None:
    assert spec["openapi"].startswith("3.1")
    validate(spec)


def test_operation_ids_are_unique(spec: dict[str, Any]) -> None:
    ids = [op["operationId"] for _, _, op in _operations(spec)]
    assert len(ids) == len(set(ids))


def test_every_operation_declares_permission_and_tag(spec: dict[str, Any]) -> None:
    for path, method, op in _operations(spec):
        assert op.get("tags"), f"{method.upper()} {path} has no tag"
        assert op.get("x-permission"), f"{method.upper()} {path} has no x-permission"


def test_permissions_exist_in_rbac_catalogue(spec: dict[str, Any]) -> None:
    from nexops.modules.identity.domain.constants import Permission

    known = {p.value for p in Permission} | {PUBLIC_PERMISSION, SELF}
    for path, method, op in _operations(spec):
        for value in (part.strip() for part in op["x-permission"].split("|")):
            assert value in known, f"{method.upper()} {path}: unknown permission {value!r}"


def test_error_responses_use_error_schema(spec: dict[str, Any]) -> None:
    shared = spec["components"]["responses"]
    for path, method, op in _operations(spec):
        for code, response in op["responses"].items():
            if not str(code).startswith(("4", "5")) or (path, method, str(code)) in NON_ERROR_BODY:
                continue
            if "$ref" in response:
                response = shared[response["$ref"].rsplit("/", 1)[-1]]
            schema = response["content"]["application/json"]["schema"]
            assert schema == {"$ref": "#/components/schemas/Error"}, (
                f"{method.upper()} {path} {code}"
            )


def test_only_auth_and_health_are_public(spec: dict[str, Any]) -> None:
    for path, method, op in _operations(spec):
        if op["x-permission"] == PUBLIC_PERMISSION:
            assert path.startswith(("/auth/", "/health")), f"{method.upper()} {path} is public"
