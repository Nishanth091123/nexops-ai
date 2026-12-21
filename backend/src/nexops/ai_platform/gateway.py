"""LLM gateway (ADR 0004): the only way the platform talks to a language model.

- Providers: Google Gemini (REST) first, then an optional OpenAI-compatible endpoint (e.g. Ollama).
- Every call: PII redaction, timeout, bounded retries on transient errors, provider fallback,
  structured-output validation, and one ``llm_usage`` row per attempt (tokens, latency, outcome).
- Without any provider, calls raise ``AiNotConfigured``. Nothing is ever invented in its place.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
import structlog

from nexops.ai_platform.models import LlmUsage
from nexops.ai_platform.prompts import Prompt
from nexops.ai_platform.redaction import redact
from nexops.core.config import Settings, get_settings
from nexops.core.context import current_request_id
from nexops.core.errors import AiNotConfigured, AiUnavailable
from nexops.core.invariants import present

log = structlog.get_logger(__name__)


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class LlmResult:
    text: str
    provider: str
    model: str
    usage: Usage


# Pause before retrying a transient error (overloaded / rate limited / timeout): 1.5 s, 3 s, ...
RETRY_BACKOFF_SECONDS = 1.5


class ProviderError(Exception):
    def __init__(self, message: str, *, outcome: str = "error", retryable: bool = False) -> None:
        super().__init__(message)
        self.outcome = outcome  # error | timeout | rate_limited | invalid_output
        self.retryable = retryable


class Provider(Protocol):
    name: str
    model: str

    def generate(
        self, system: str, user: str, *, schema: dict[str, Any] | None, params: dict[str, Any]
    ) -> LlmResult: ...

    def stream(
        self, system: str, user: str, *, params: dict[str, Any], usage: Usage
    ) -> Iterator[str]: ...


def _http_error(exc: Exception) -> ProviderError:
    if isinstance(exc, httpx.TimeoutException):
        return ProviderError("The AI provider timed out.", outcome="timeout", retryable=True)
    return ProviderError(f"Could not reach the AI provider ({type(exc).__name__}).", retryable=True)


def _provider_reason(resp: httpx.Response) -> str:
    """The provider's own short explanation (e.g. "The model is overloaded"), never the key."""
    try:
        error = resp.json().get("error") or {}
        message = str(error.get("message") or error.get("status") or "")
    except (ValueError, AttributeError):
        message = ""
    message = " ".join(message.split())[:160].rstrip(".")
    return f": {message}" if message else ""


def _status_error(resp: httpx.Response, provider: str) -> ProviderError:
    reason = _provider_reason(resp)
    if resp.status_code == 404:
        return ProviderError(
            f"{provider} model not found (HTTP 404){reason}.", outcome="model_not_found"
        )
    if resp.status_code == 429:
        return ProviderError(
            f"{provider} rate limit reached (HTTP 429){reason}.",
            outcome="rate_limited",
            retryable=True,
        )
    if resp.status_code >= 500:
        return ProviderError(
            f"{provider} returned HTTP {resp.status_code}{reason}.", retryable=True
        )
    # 400/401/403/404: wrong key, model name or request; retrying will not help.
    return ProviderError(f"{provider} rejected the request (HTTP {resp.status_code}){reason}.")


def _gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Gemini's responseSchema uses upper-case OpenAPI type names."""
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "type" and isinstance(value, str):
            out[key] = value.upper()
        elif key == "properties" and isinstance(value, dict):
            out[key] = {k: _gemini_schema(v) for k, v in value.items()}
        elif key == "items" and isinstance(value, dict):
            out[key] = _gemini_schema(value)
        else:
            out[key] = value
    return out


class GeminiProvider:
    name = "gemini"

    def __init__(
        self, settings: Settings, client: httpx.Client | None = None, *, model: str | None = None
    ) -> None:
        api_key = present(settings.gemini_api_key, "GEMINI_API_KEY")
        self.model = model or settings.gemini_model
        self._base = settings.gemini_base_url.rstrip("/")
        self._headers = {"x-goog-api-key": api_key.get_secret_value()}
        self._client = client or httpx.Client(timeout=settings.llm_timeout_seconds)
        self._send_thinking_level = True

    # Gemini 3 models think before answering ("high" by default), and the thinking tokens share
    # maxOutputTokens with the answer. Ask for light thinking, keep the recommended default
    # temperature (1.0), and give the thinking its own headroom so answers are not cut off.
    THINKING_LEVEL = "low"
    THINKING_HEADROOM = 8192

    @property
    def _thinking_model(self) -> bool:
        return self.model.startswith(("gemini-3", "gemini-2.5"))

    def _thinking_config(self) -> dict[str, Any] | None:
        if self.model.startswith("gemini-3"):
            return {"thinkingLevel": self.THINKING_LEVEL}
        if self.model.startswith("gemini-2.5-flash"):
            return {"thinkingBudget": 0}  # 2.5 Flash can skip thinking; fastest answers
        return None  # 2.5 Pro must think: it only gets the extra token headroom

    def _body(self, system: str, user: str, params: dict[str, Any]) -> dict[str, Any]:
        config: dict[str, Any] = {"maxOutputTokens": params.get("max_output_tokens", 2048)}
        if self._thinking_model:
            config["maxOutputTokens"] += self.THINKING_HEADROOM
            if not self.model.startswith("gemini-3"):
                config["temperature"] = params.get("temperature", 0.2)
            thinking = self._thinking_config()
            if thinking and self._send_thinking_level:
                config["thinkingConfig"] = thinking
        else:
            config["temperature"] = params.get("temperature", 0.2)
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": config,
        }

    def _rejects_thinking_level(self, resp: httpx.Response) -> bool:
        """A model that does not know thinkingLevel answers 400: retry once without it."""
        if resp.status_code != 400 or not self._send_thinking_level:
            return False
        if "thinking" not in resp.text.lower():
            return False
        self._send_thinking_level = False
        log.warning("gemini_thinking_level_unsupported", model=self.model)
        return True

    @staticmethod
    def _text(payload: dict[str, Any]) -> str:
        candidates = payload.get("candidates") or []
        if not candidates:
            reason = (payload.get("promptFeedback") or {}).get("blockReason")
            if reason:
                raise ProviderError(f"Gemini blocked the request ({reason}).")
            return ""
        cand = candidates[0]
        if cand.get("finishReason") in {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"}:
            raise ProviderError(f"Gemini stopped for safety reasons ({cand['finishReason']}).")
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text and cand.get("finishReason") == "MAX_TOKENS":
            raise ProviderError("Gemini used its whole output budget before answering.")
        return text

    @staticmethod
    def _usage(payload: dict[str, Any], usage: Usage) -> None:
        meta = payload.get("usageMetadata") or {}
        usage.input_tokens = int(meta.get("promptTokenCount", usage.input_tokens))
        usage.output_tokens = int(
            meta.get("candidatesTokenCount", 0) + meta.get("thoughtsTokenCount", 0)
            or usage.output_tokens
        )

    def generate(
        self, system: str, user: str, *, schema: dict[str, Any] | None, params: dict[str, Any]
    ) -> LlmResult:
        body = self._body(system, user, params)
        if schema is not None:
            body["generationConfig"]["responseMimeType"] = "application/json"
            body["generationConfig"]["responseSchema"] = _gemini_schema(schema)
        url = f"{self._base}/models/{self.model}:generateContent"
        try:
            resp = self._client.post(url, json=body, headers=self._headers)
            if self._rejects_thinking_level(resp):
                body["generationConfig"].pop("thinkingConfig", None)
                resp = self._client.post(url, json=body, headers=self._headers)
        except httpx.HTTPError as exc:
            raise _http_error(exc) from exc
        if resp.status_code != 200:
            raise _status_error(resp, "Gemini")
        payload = resp.json()
        usage = Usage()
        self._usage(payload, usage)
        return LlmResult(self._text(payload), self.name, self.model, usage)

    def stream(
        self, system: str, user: str, *, params: dict[str, Any], usage: Usage
    ) -> Iterator[str]:
        url = f"{self._base}/models/{self.model}:streamGenerateContent?alt=sse"
        for attempt in (1, 2):
            try:
                with self._client.stream(
                    "POST", url, json=self._body(system, user, params), headers=self._headers
                ) as resp:
                    if resp.status_code != 200:
                        resp.read()
                        if attempt == 1 and self._rejects_thinking_level(resp):
                            continue
                        raise _status_error(resp, "Gemini")
                    emitted = False
                    last: dict[str, Any] = {}
                    for line in resp.iter_lines():
                        if not line.startswith("data:"):
                            continue
                        payload = json.loads(line[5:].strip())
                        last = payload
                        self._usage(payload, usage)
                        cands = payload.get("candidates") or []
                        if cands and cands[0].get("finishReason") == "MAX_TOKENS" and emitted:
                            return  # the answer so far is kept; it just ran long
                        text = self._text(payload)
                        if text:
                            emitted = True
                            yield text
                    if not emitted:
                        self._text(last)  # raises with the reason (blocked, budget used up)
                        raise ProviderError("Gemini returned an empty answer.")
                    return
            except httpx.HTTPError as exc:
                raise _http_error(exc) from exc


class OpenAICompatibleProvider:
    """Any OpenAI-compatible chat endpoint: Ollama, vLLM, LM Studio, OpenRouter, ..."""

    name = "openai_compatible"

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        base = present(settings.fallback_llm_base_url, "FALLBACK_LLM_BASE_URL").rstrip("/")
        self._url = (base if base.endswith("/v1") else base + "/v1") + "/chat/completions"
        self.model = present(settings.fallback_llm_model, "FALLBACK_LLM_MODEL")
        key = settings.fallback_llm_api_key
        self._headers = {"Authorization": f"Bearer {key.get_secret_value()}"} if key else {}
        self._client = client or httpx.Client(timeout=settings.llm_timeout_seconds)

    def _body(self, system: str, user: str, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": params.get("temperature", 0.2),
            "max_tokens": params.get("max_output_tokens", 2048),
        }

    def generate(
        self, system: str, user: str, *, schema: dict[str, Any] | None, params: dict[str, Any]
    ) -> LlmResult:
        body = self._body(system, user, params)
        if schema is not None:
            body["response_format"] = {"type": "json_object"}
            body["messages"][0]["content"] += (
                "\nReply with one JSON object matching this JSON Schema: " + json.dumps(schema)
            )
        try:
            resp = self._client.post(self._url, json=body, headers=self._headers)
        except httpx.HTTPError as exc:
            raise _http_error(exc) from exc
        if resp.status_code != 200:
            raise _status_error(resp, "Fallback LLM")
        payload = resp.json()
        meta = payload.get("usage") or {}
        usage = Usage(int(meta.get("prompt_tokens", 0)), int(meta.get("completion_tokens", 0)))
        choices = payload.get("choices") or [{}]
        text = (choices[0].get("message") or {}).get("content") or ""
        return LlmResult(text, self.name, self.model, usage)

    def stream(
        self, system: str, user: str, *, params: dict[str, Any], usage: Usage
    ) -> Iterator[str]:
        body = self._body(system, user, params) | {
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        try:
            with self._client.stream("POST", self._url, json=body, headers=self._headers) as resp:
                if resp.status_code != 200:
                    resp.read()
                    raise _status_error(resp, "Fallback LLM")
                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    payload = json.loads(data)
                    if payload.get("usage"):
                        usage.input_tokens = int(payload["usage"].get("prompt_tokens", 0))
                        usage.output_tokens = int(payload["usage"].get("completion_tokens", 0))
                    for choice in payload.get("choices") or []:
                        delta = (choice.get("delta") or {}).get("content")
                        if delta:
                            yield delta
        except httpx.HTTPError as exc:
            raise _http_error(exc) from exc


UsageSink = Callable[[dict[str, Any]], None]


def _db_usage_sink(row: dict[str, Any]) -> None:
    """Usage rows are written in their own transaction so failed requests are still counted."""
    from nexops.db.session import get_sessionmaker

    try:
        with get_sessionmaker()() as db:
            db.add(LlmUsage(**row))
            db.commit()
    except Exception:  # usage logging must never break the user's request
        log.exception("llm_usage_write_failed")


class LlmGateway:
    def __init__(
        self, providers: list[Provider], *, max_retries: int = 1, sink: UsageSink | None = None
    ) -> None:
        self.providers = providers
        self.max_retries = max_retries
        self.sink = sink or _db_usage_sink
        # Models the provider answered 404 for: skipped from then on (per process).
        self._missing_models: set[str] = set()

    @property
    def configured(self) -> bool:
        return bool(self.providers)

    def describe(self) -> str:
        return ", ".join(f"{p.name}:{p.model}" for p in self.providers) or "none"

    def _record(
        self,
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID | None,
        service: str,
        provider: Provider,
        prompt_version_id: uuid.UUID | None,
        usage: Usage,
        started: float,
        outcome: str,
    ) -> None:
        self.sink(
            {
                "tenant_id": tenant_id,
                "user_id": user_id,
                "service": service,
                "provider": provider.name,
                "model": provider.model,
                "prompt_version_id": prompt_version_id,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                # Pricing differs per account and tier: tokens are the source of truth.
                "cost_usd": 0,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "outcome": outcome,
                "request_id": current_request_id(),
                "created_at": datetime.now(UTC),
            }
        )

    def _require(self) -> None:
        if not self.providers:
            raise AiNotConfigured(
                "AI is not configured. An administrator needs to set GEMINI_API_KEY (or a fallback "
                "LLM) in the server environment. See Administration > Integrations."
            )

    def generate(
        self,
        prompt: Prompt,
        values: dict[str, str],
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID | None,
        service: str,
        prompt_version_id: uuid.UUID | None,
        json_output: bool = False,
    ) -> tuple[Any, LlmResult]:
        """Run a prompt; returns parsed JSON (``json_output``) or text, plus the raw result."""
        self._require()
        user = redact(prompt.render(**values))
        last: ProviderError | None = None
        first: ProviderError | None = None
        for index, provider in enumerate(self.providers):
            if provider.model in self._missing_models:
                continue
            for attempt in range(self.max_retries + 1):
                if attempt:
                    time.sleep(RETRY_BACKOFF_SECONDS * attempt)
                started = time.monotonic()
                try:
                    result = provider.generate(
                        prompt.system,
                        user,
                        schema=prompt.output_schema if json_output else None,
                        params=prompt.params,
                    )
                    output: Any = result.text
                    if json_output:
                        try:
                            output = json.loads(_strip_fences(result.text))
                        except ValueError as exc:
                            raise ProviderError(
                                "The AI returned malformed JSON.",
                                outcome="invalid_output",
                                retryable=True,
                            ) from exc
                        if not isinstance(output, dict):
                            raise ProviderError(
                                "The AI returned an unexpected shape.",
                                outcome="invalid_output",
                                retryable=True,
                            )
                except ProviderError as exc:
                    self._record(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        service=service,
                        provider=provider,
                        prompt_version_id=prompt_version_id,
                        usage=Usage(),
                        started=started,
                        outcome=exc.outcome,
                    )
                    log.warning(
                        "llm_call_failed",
                        provider=provider.name,
                        outcome=exc.outcome,
                        detail=str(exc),
                    )
                    last = exc
                    first = first or exc
                    if exc.outcome == "model_not_found":
                        self._missing_models.add(provider.model)
                    if not exc.retryable:
                        break
                    continue
                self._record(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    service=service,
                    provider=provider,
                    prompt_version_id=prompt_version_id,
                    usage=result.usage,
                    started=started,
                    outcome="fallback" if index else "ok",
                )
                return output, result
        raise AiUnavailable(_unavailable_message(first, last, len(self.providers)))

    def stream(
        self,
        prompt: Prompt,
        values: dict[str, str],
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID | None,
        service: str,
        prompt_version_id: uuid.UUID | None,
    ) -> Iterator[str]:
        """Yield text deltas. Falls back to the next provider only before the first delta."""
        self._require()
        user = redact(prompt.render(**values))
        last: ProviderError | None = None
        first: ProviderError | None = None
        attempts = [
            (index, provider, attempt)
            for index, provider in enumerate(self.providers)
            for attempt in range(self.max_retries + 1)
        ]
        for index, provider, attempt in attempts:
            if provider.model in self._missing_models:
                continue
            if attempt and (last is None or not last.retryable):
                continue  # only transient errors (overloaded, rate limit, timeout) are retried
            if attempt:
                time.sleep(RETRY_BACKOFF_SECONDS * attempt)
            started = time.monotonic()
            usage = Usage()
            emitted = False
            try:
                for delta in provider.stream(
                    prompt.system, user, params=prompt.params, usage=usage
                ):
                    emitted = True
                    yield delta
            except ProviderError as exc:
                first = first or exc
                if exc.outcome == "model_not_found":
                    self._missing_models.add(provider.model)
                log.warning(
                    "llm_stream_failed",
                    provider=provider.name,
                    outcome=exc.outcome,
                    detail=str(exc),
                )
                self._record(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    service=service,
                    provider=provider,
                    prompt_version_id=prompt_version_id,
                    usage=usage,
                    started=started,
                    outcome=exc.outcome,
                )
                last = exc
                if emitted:
                    raise AiUnavailable(f"The AI answer was interrupted: {exc}") from exc
                continue
            self._record(
                tenant_id=tenant_id,
                user_id=user_id,
                service=service,
                provider=provider,
                prompt_version_id=prompt_version_id,
                usage=usage,
                started=started,
                outcome="fallback" if index else "ok",
            )
            return
        raise AiUnavailable(_unavailable_message(first, last, len(self.providers)))


def _unavailable_message(
    first: ProviderError | None, last: ProviderError | None, providers: int
) -> str:
    """Name the main model's error (the useful one), and say when backups were also tried."""
    if first is None:
        return "AI unavailable."
    tried = (
        f" Backup models were tried too ({last})." if providers > 1 and last is not first else ""
    )
    return f"The AI service is unavailable right now: {first}{tried}"


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return text.strip()


_override: LlmGateway | None = None


def set_gateway_override(gateway: LlmGateway | None) -> None:
    """Tests install a gateway with scripted providers here; production never calls this."""
    global _override
    _override = gateway


def get_gateway(settings: Settings | None = None) -> LlmGateway:
    if _override is not None:
        return _override
    settings = settings or get_settings()
    providers: list[Provider] = []
    if settings.gemini_api_key:
        providers.append(GeminiProvider(settings))
        # Backup Gemini models for when the main one is overloaded (HTTP 503) or rate limited.
        for model in settings.gemini_fallback_models:
            if model and model != settings.gemini_model:
                providers.append(GeminiProvider(settings, model=model))
    if settings.fallback_llm_base_url and settings.fallback_llm_model:
        providers.append(OpenAICompatibleProvider(settings))
    return LlmGateway(providers, max_retries=settings.llm_max_retries)
