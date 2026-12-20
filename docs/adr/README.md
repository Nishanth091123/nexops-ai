# Architecture Decision Records

| ADR | Decision |
|---|---|
| [0001](0001-modular-monolith.md) | Modular monolith with a separate worker |
| [0002](0002-core-lifecycle-first.md) | Build the core ticket lifecycle before AI features |
| [0003](0003-simulated-automation.md) | Automation runs against a labelled simulated IT environment |
| [0004](0004-llm-provider.md) | Gemini 2.5 Flash behind an LLM gateway, Ollama as fallback |
| [0005](0005-embeddings.md) | bge-small-en-v1.5 embeddings (384-dim) and bge-reranker-base |
| [0006](0006-authentication.md) | Own JWT auth with refresh rotation; TOTP and OIDC later |
| [0007](0007-background-jobs.md) | Celery with Redis for background jobs |
| [0008](0008-file-storage.md) | S3-compatible object storage |
| [0009](0009-hosting.md) | Render (API + worker), Neon (Postgres), Cloudflare Pages or Vercel (web) |
| [0010](0010-observability.md) | JSON logs, Sentry, Langfuse and MLflow |
| [0011](0011-frontend-stack.md) | Tailwind, shadcn/ui, Recharts, React Hook Form, Zod, Lucide, Vitest |
| [0012](0012-multi-tenancy.md) | Shared schema with tenant_id; row-level security later |
| [0013](0013-testing.md) | Testing strategy |
| [0014](0014-runtime-versions.md) | Pinned runtimes and lock files |
| [0015](0015-role-portals.md) | Three role portals; engineers scoped to their own groups |
