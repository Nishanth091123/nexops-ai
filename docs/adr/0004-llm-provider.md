# ADR 0004: Gemini Flash behind an LLM gateway, OpenAI-compatible fallback

- Status: Accepted (2026-12-01, approved by the project owner as decision D4)
- Amended 2026-12-13 (Day 4): default model changed from Gemini 2.5 Flash to `gemini-3.8-flash`.

## Context
Cost, latency and a free tier matter; the app must keep working when the key is missing.

## Decision
All LLM calls go through one gateway: versioned prompts, structured-output validation, retries with timeouts, provider fallback (Gemini, then an optional OpenAI-compatible endpoint such as Ollama), PII redaction before sending, and usage logging per call. Without any provider the AI endpoints return a `not_configured` state.

The model is a setting (`GEMINI_MODEL`), not code.

### Amendment (Day 4)
Google's Gemini API deprecation schedule no longer offers the 2.5 models to new API keys and recommends Gemini 3.8 Flash (or 3.5 Flash-Lite for the lowest cost). A key created for this project would not be able to call 2.5 Flash, so the default is `gemini-3.8-flash`. Same role in the design (fast, cheap Flash tier with JSON-schema output); only the default value changed.

## Consequences
Providers are swappable; every AI answer is traceable to a prompt version and model (`prompt_versions` and `llm_usage` tables).

The gateway uses the Gemini REST API directly (`generateContent` and `streamGenerateContent?alt=sse`, key in the `x-goog-api-key` header) instead of an SDK, so request and response shapes are covered by tests with a mocked HTTP transport. A real key has not been tested yet; the owner adds it at the end.

## Alternatives considered
Calling the Gemini SDK directly from features.
