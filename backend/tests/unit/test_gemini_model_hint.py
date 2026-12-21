"""Integrations test: a wrong Gemini model name is reported with the models the key can use."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from nexops.core.config import Settings
from nexops.modules.admin.application import integrations


def test_unknown_model_lists_available_flash_models(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(url: str, **_: Any) -> httpx.Response:
        req = httpx.Request("GET", url)
        if url.endswith("/models"):
            models = [
                {
                    "name": "models/gemini-3.5-flash",
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-3.1-flash-lite",
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-3.1-flash-tts-preview",
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-embedding-001",
                    "supportedGenerationMethods": ["embedContent"],
                },
            ]
            return httpx.Response(200, json={"models": models}, request=req)
        return httpx.Response(404, json={"error": {"code": 404}}, request=req)

    monkeypatch.setattr(integrations.httpx, "get", fake_get)
    settings = Settings(gemini_api_key="test-key", gemini_model="gemini-9-flash")  # type: ignore[arg-type]
    row = integrations.test("gemini", settings)
    assert row["status"] == "error"
    assert "gemini-9-flash was not found" in row["detail"]
    assert "gemini-3.5-flash, gemini-3.1-flash-lite" in row["detail"]
    assert "tts" not in row["detail"]


def test_live_check_reports_each_model_and_names_a_working_backup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexops.ai_platform import gateway

    def fake_post(self: Any, url: str, **_: Any) -> httpx.Response:
        req = httpx.Request("POST", url)
        if "gemini-3.8-flash" in url:
            body = {"error": {"code": 503, "message": "The model is overloaded. Try later."}}
            return httpx.Response(503, json=body, request=req)
        reply = {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}
        return httpx.Response(200, json=reply, request=req)

    monkeypatch.setattr(
        integrations.httpx,
        "get",
        lambda url, **_: httpx.Response(200, request=httpx.Request("GET", url)),
    )
    monkeypatch.setattr(gateway.httpx.Client, "post", fake_post)
    settings = Settings(gemini_api_key="k", gemini_model="gemini-3.8-flash")  # type: ignore[arg-type]
    row = integrations.test("gemini", settings)
    assert row["status"] == "configured"
    assert "backup gemini-3.5-flash-lite works" in row["detail"]
    assert "HTTP 503: The model is overloaded. Try later. |" in row["detail"]
