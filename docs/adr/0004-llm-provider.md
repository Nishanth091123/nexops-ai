# ADR 0004: Gemini 2.5 Flash behind an LLM gateway, Ollama as fallback

- Status: Accepted (2026-12-01, approved by the project owner as decision D4)

## Context
Cost, latency and a free tier matter; the app must keep working when the key is missing.

## Decision
All LLM calls go through one gateway: versioned prompts, structured-output validation, retries with timeouts, provider fallback (Gemini, then an optional OpenAI-compatible endpoint such as Ollama), PII redaction before sending, and usage logging per call. Without any provider the AI endpoints return a `not_configured` state.

## Consequences
Providers are swappable; every AI answer is traceable to a prompt version and model.

## Alternatives considered
Calling the Gemini SDK directly from features.
