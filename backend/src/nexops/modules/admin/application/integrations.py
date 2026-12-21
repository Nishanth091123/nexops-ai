"""Integration status and live checks. Secrets are never returned; only whether they are set.

Live checks make a real, read-only call (listing a model, an SMTP handshake). A missing key is
reported as ``not_configured`` with setup steps; it is never shown as working.
"""

from __future__ import annotations

import smtplib
import ssl
from datetime import UTC, datetime
from typing import Any

import httpx

from nexops.core.config import Settings
from nexops.core.invariants import present

DEFINITIONS: dict[str, str] = {
    "gemini": "Google Gemini (primary LLM)",
    "fallback_llm": "Fallback LLM (Ollama or OpenAI-compatible)",
    "embeddings": "Embedding model (knowledge search)",
    "smtp": "Email (SMTP)",
    "simulated_env": "Simulated IT environment (automation)",
}


def _row(key: str, status: str, detail: str | None, checked: bool = False) -> dict[str, Any]:
    return {
        "key": key,
        "name": DEFINITIONS[key],
        "status": status,
        "detail": detail,
        "last_checked_at": datetime.now(UTC) if checked else None,
    }


def status_of(key: str, settings: Settings) -> dict[str, Any]:
    if key == "gemini":
        if settings.gemini_api_key is None:
            return _row(
                key,
                "not_configured",
                "Set GEMINI_API_KEY (Google AI Studio key) and optionally GEMINI_MODEL "
                "in the backend environment, then restart the API. "
                "AI features stay off until then.",
            )
        return _row(
            key, "configured", f"Model: {settings.gemini_model}. Use Test to check the key."
        )
    if key == "fallback_llm":
        if not (settings.fallback_llm_base_url and settings.fallback_llm_model):
            return _row(
                key,
                "not_configured",
                "Optional. Set FALLBACK_LLM_BASE_URL (e.g. http://localhost:11434 for "
                "Ollama) and FALLBACK_LLM_MODEL to enable provider fallback.",
            )
        return _row(
            key, "configured", f"{settings.fallback_llm_model} at {settings.fallback_llm_base_url}"
        )
    if key == "smtp":
        if not settings.smtp_host:
            return _row(
                key,
                "not_configured",
                "Set SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD and SMTP_FROM. "
                "Until then, invitation and reset emails are written to the labelled dev mailbox.",
            )
        return _row(key, "configured", f"{settings.smtp_host}:{settings.smtp_port}")
    if key == "embeddings":
        from nexops.ai_platform.embeddings import embedder_status

        status, detail = embedder_status(settings)
        return _row(key, status, detail)
    if key == "simulated_env":
        return _row(
            key,
            "configured",
            "Built-in simulated directory, hosts and printers (synthetic). Approved workflows "
            "run here and every run is labelled Simulated. No real system is connected.",
        )
    raise KeyError(key)


def list_status(settings: Settings) -> list[dict[str, Any]]:
    return [status_of(k, settings) for k in DEFINITIONS]


def _gemini_flash_models(settings: Settings, api_key: str) -> list[str]:
    """Flash text models this key can call (generateContent), newest names first."""
    try:
        resp = httpx.get(
            f"{settings.gemini_base_url.rstrip('/')}/models",
            params={"pageSize": 200},
            headers={"x-goog-api-key": api_key},
            timeout=10,
        )
        models = resp.json().get("models", []) if resp.status_code == 200 else []
    except (httpx.HTTPError, ValueError):
        return []
    names = [
        str(m.get("name", "")).removeprefix("models/")
        for m in models
        if "generateContent" in m.get("supportedGenerationMethods", [])
    ]
    flash = [
        n
        for n in names
        if "flash" in n and not any(x in n for x in ("image", "tts", "live", "audio"))
    ]
    return sorted(flash, reverse=True)[:8]


def _gemini_live_check(settings: Settings) -> dict[str, Any]:
    """Ask each configured Gemini model for a one-word answer and report every result.

    Listing a model only proves the name exists; this shows which models actually answer
    right now (an overloaded model returns HTTP 503), so the admin can pick a working one.
    """
    from nexops.ai_platform.gateway import GeminiProvider, ProviderError

    models = [settings.gemini_model] + [
        m for m in settings.gemini_fallback_models if m and m != settings.gemini_model
    ]
    results: list[str] = []
    working: list[str] = []
    for model in models:
        provider = GeminiProvider(settings, model=model)
        try:
            provider.generate(
                "Reply with the single word OK.",
                "ping",
                schema=None,
                params={"max_output_tokens": 64},
            )
        except ProviderError as exc:
            results.append(f"{model}: {exc}")
            continue
        working.append(model)
        results.append(f"{model}: answered")
    summary = " | ".join(results)
    if not working:
        return _row("gemini", "error", f"No Gemini model answered. {summary}", True)
    if working[0] != settings.gemini_model:
        return _row(
            "gemini",
            "configured",
            f"Main model is not answering; backup {working[0]} works. {summary}",
            True,
        )
    return _row("gemini", "configured", f"Key accepted and answering. {summary}", True)


def test(key: str, settings: Settings) -> dict[str, Any]:
    row = status_of(key, settings)
    if row["status"] != "configured":
        return {**row, "last_checked_at": datetime.now(UTC)}
    try:
        if key == "gemini":
            api_key = present(settings.gemini_api_key, "GEMINI_API_KEY")
            resp = httpx.get(
                f"{settings.gemini_base_url.rstrip('/')}/models/{settings.gemini_model}",
                headers={"x-goog-api-key": api_key.get_secret_value()},
                timeout=10,
            )
            if resp.status_code == 404:
                # The key works but the model name does not exist: name the ones that do.
                names = _gemini_flash_models(settings, api_key.get_secret_value())
                hint = f" Available Flash models: {', '.join(names)}." if names else ""
                return _row(
                    key,
                    "error",
                    f"Model {settings.gemini_model} was not found (HTTP 404). "
                    f"Set GEMINI_MODEL to an available model.{hint}",
                    True,
                )
            if resp.status_code != 200:
                return _row(
                    key,
                    "error",
                    f"Gemini answered HTTP {resp.status_code}. Check the key and model name.",
                    True,
                )
            return _gemini_live_check(settings)
        if key == "fallback_llm":
            base = (settings.fallback_llm_base_url or "").rstrip("/")
            url = (base if base.endswith("/v1") else base + "/v1") + "/models"
            fb_key = settings.fallback_llm_api_key
            headers = {"Authorization": f"Bearer {fb_key.get_secret_value()}"} if fb_key else {}
            resp = httpx.get(url, headers=headers, timeout=5)
            if resp.status_code != 200:
                return _row(key, "error", f"Fallback LLM answered HTTP {resp.status_code}.", True)
            return _row(key, "configured", "Fallback LLM server is reachable.", True)
        if key == "embeddings":
            from nexops.ai_platform.embeddings import get_embedder

            embedder = get_embedder(settings)
            if embedder is None:
                from nexops.ai_platform.embeddings import embedder_status

                return _row(key, "error", embedder_status(settings)[1], True)
            vector = embedder.embed_query("printer offline")
            return _row(
                key, "configured", f"Model loaded; produced a {len(vector)}-dim vector.", True
            )
        if key == "smtp":
            with smtplib.SMTP(settings.smtp_host or "", settings.smtp_port, timeout=10) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if settings.smtp_username and settings.smtp_password:
                    smtp.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            return _row(key, "configured", "SMTP login succeeded.", True)
    except (httpx.HTTPError, OSError, smtplib.SMTPException) as exc:
        return _row(key, "error", f"Check failed: {type(exc).__name__}.", True)
    return {**row, "last_checked_at": datetime.now(UTC)}
