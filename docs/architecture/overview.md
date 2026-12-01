# Architecture overview

The full Stage 1 write-up (requirements, modules A–M, roles, security model, 7-day plan) lives
in the project's Stage 1 document. This page is the in-repo summary.

```
Browser (React SPA)
   │  HTTPS, JWT access token + HttpOnly refresh cookie
   ▼
FastAPI API  ── modules: identity · tickets · sla · knowledge · analytics · notifications · admin · audit
   │            AI services: ticket_intelligence · knowledge_retrieval · copilot ·
   │                         predictive_analytics · workflow_automation
   │            ai_platform: LLM gateway, prompts, usage, embeddings
   ├── Postgres 16 + pgvector (Neon in the cloud)
   ├── Redis (Celery broker, rate limits, cache)
   └── Celery worker (ingestion, embeddings, training, automation runs)
            └── Simulated IT environment (labelled) / real adapters ("Not configured")
```

Layers inside each module (Clean Architecture):
- `domain`: constants, rules and value objects; no framework imports.
- `application`: use cases; checks permissions, writes audit entries, owns transactions.
- `infrastructure`: SQLAlchemy models and repositories, external adapters.
- `api`: FastAPI routers and Pydantic schemas matching `docs/api/openapi.yaml`.

Safety rules that shape the design:
- AI output is a *suggestion* with reasons and confidence; people accept, edit or reject it, and
  every decision is audited.
- Automation is a fixed catalogue of typed actions behind approval ([ADR 0003](../adr/0003-simulated-automation.md)).
  No AI-generated shell commands are ever executed.
- Missing keys or integrations produce a visible `not_configured` state, never fake success.

See also: [data model](data-model.md), [API contract](../api/openapi.yaml), [ADRs](../adr/README.md).
