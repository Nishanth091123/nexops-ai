"""The implemented API matches the contract in docs/api/openapi.yaml for every built operation."""

from __future__ import annotations

from pathlib import Path

import yaml

from nexops.main import create_app

SPEC = yaml.safe_load(
    (Path(__file__).resolve().parents[3] / "docs" / "api" / "openapi.yaml").read_text()
)
METHODS = {"get", "post", "put", "patch", "delete"}
# Built in later stages (AI/RAG Day 4, ML + automation Day 5); everything else must exist now.
LATER_TAGS = {"Knowledge", "Copilot", "Automation", "Predictions"}
LATER_OPS = {
    "previewClassification",
    "listTicketSuggestions",
    "generateSolution",
    "decideSuggestion",
    "getAiUsage",
    "listPrompts",
}


def _contract_ops() -> dict[str, tuple[str, str]]:
    return {
        op["operationId"]: (method, path)
        for path, item in SPEC["paths"].items()
        for method, op in item.items()
        if method in METHODS
    }


def _app_ops() -> dict[str, tuple[str, str]]:
    spec = create_app().openapi()
    return {
        op["operationId"]: (method, path.removeprefix("/api/v1"))
        for path, item in spec["paths"].items()
        for method, op in item.items()
        if method in METHODS
    }


def test_every_implemented_operation_is_in_the_contract_with_same_route() -> None:
    contract, app = _contract_ops(), _app_ops()
    for op_id, route in app.items():
        assert op_id in contract, f"{op_id} is not in the contract"
        assert contract[op_id] == route, f"{op_id}: app {route} != contract {contract[op_id]}"


def test_all_day2_operations_are_implemented() -> None:
    app = _app_ops()
    expected = {
        op["operationId"]
        for item in SPEC["paths"].values()
        for method, op in item.items()
        if method in METHODS
        and not set(op["tags"]) & LATER_TAGS
        and op["operationId"] not in LATER_OPS
    }
    missing = expected - set(app)
    assert not missing, f"not implemented yet: {sorted(missing)}"
