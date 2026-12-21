"""Application settings, read from environment variables (12-factor).

Integrations that need credentials (Gemini, SMTP, Neon) report a clear ``not_configured``
state when their variables are missing, instead of pretending to work.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class IntegrationState(StrEnum):
    CONFIGURED = "configured"
    NOT_CONFIGURED = "not_configured"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # The repo-root .env (shared with Docker Compose) first, then backend/.env overrides.
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # an empty VAR= means "not configured", not ""
        extra="ignore",
        case_sensitive=False,
    )

    environment: Environment = Environment.DEVELOPMENT
    app_name: str = "NexOps AI"
    # Single tenant until multi-tenant onboarding (ADR 0012); every row still carries tenant_id.
    default_tenant_slug: str = "default"
    # Public URL of the web app, used in invitation and password-reset links.
    frontend_url: str = "http://localhost:5173"

    # Database: local Postgres + pgvector by default; set to the Neon URL in the cloud.
    database_url: str = "postgresql+psycopg://nexops:nexops@127.0.0.1:5432/nexops"
    redis_url: str = "redis://127.0.0.1:6379/0"

    # Auth
    jwt_secret: SecretStr = SecretStr("dev-only-change-me-dev-only-change-me")
    jwt_issuer: str = "nexops-ai"
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    # Refresh cookie "Secure" flag. Default: on everywhere except development/test over http.
    cookie_secure: bool | None = None
    # Read the client IP from X-Forwarded-For (only behind a trusted reverse proxy).
    trust_proxy_headers: bool = False
    # How many trusted proxies append to X-Forwarded-For (nginx alone: 1; a CDN + nginx: 2).
    # The client IP is taken that many entries from the right, so a client cannot spoof it by
    # sending its own X-Forwarded-For header.
    trusted_proxy_hops: int = Field(default=1, ge=1, le=5)
    # Sign-in attempts per 5 minutes. Only a dedicated end-to-end test stack raises these.
    login_rate_per_ip: int = 30
    login_rate_per_email: int = 10
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    invitation_days: int = 7
    password_reset_minutes: int = 30

    # AI providers (empty = not configured; the UI shows a labelled setup state)
    gemini_api_key: SecretStr | None = None
    # 2.5 models are no longer offered to new API keys; 3.8 Flash is the current stable Flash.
    gemini_model: str = "gemini-3.8-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    # Tried in order when the main model is overloaded or rate limited; a model the key cannot
    # use (HTTP 404) is skipped. JSON list in the environment, e.g. ["gemini-3.5-flash-lite"].
    # (2.5 models are not offered to new API keys: Google answers 404 for them.)
    gemini_fallback_models: list[str] = Field(
        default_factory=lambda: [
            "gemini-3.5-flash-lite",
            "gemini-3.5-flash",
            "gemini-3.1-flash-lite",
        ]
    )
    fallback_llm_base_url: str | None = (
        None  # OpenAI-compatible, e.g. Ollama http://localhost:11434
    )
    fallback_llm_model: str | None = None
    fallback_llm_api_key: SecretStr | None = None
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 1
    # Embeddings need the optional "embeddings" extra (sentence-transformers) and the model files.
    # Off: search runs keyword-only and says so (search_mode: keyword_only).
    embeddings_enabled: bool = False
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    # General API rate limits (requests per minute), on top of the stricter per-endpoint ones.
    api_rate_per_minute_ip: int = 600
    api_rate_per_minute_user: int = 300
    # Largest JSON/form body accepted (uploads use max_upload_mb).
    max_json_body_kb: int = 256
    # Swagger UI at /api/v1/docs. Off by default in production.
    api_docs_enabled: bool | None = None
    # Per-user AI rate limits (requests per minute)
    copilot_rate_per_minute: int = 20
    classify_rate_per_minute: int = 30

    # Background jobs (Celery on Redis). Eager runs jobs inline: tests and single-process demos.
    jobs_eager: bool = False
    # New tickets go to the least-loaded engineer of the category's assignment group.
    auto_assign: bool = True
    # Route tickets without a category from their text (trained classifier, no API key needed).
    auto_route: bool = True
    auto_route_min_confidence: float = 0.45
    # Run the periodic jobs (SLA risk scoring, approval expiry) on a thread inside the API.
    # For single-instance hosts without a Celery beat process (Render free plan). One API
    # instance only, or the jobs run once per instance (they are idempotent, so that is safe).
    in_process_scheduler: bool = False

    # Shared secret the edge proxy (Cloudflare Pages Function) sends as X-Edge-Secret. When set,
    # every API request without it is refused, so the API cannot be called around the edge.
    edge_secret: SecretStr | None = None

    # Email (empty = reset/invitation links go to the labelled dev mailbox)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str = "NexOps AI <no-reply@nexops.local>"
    dev_mailbox_dir: str = "./var/dev-mailbox"

    # ML models (python -m nexops.ml.train). Artifacts are joblib files checked by SHA-256.
    model_dir: str = "./var/models"
    mlflow_tracking_uri: str = "sqlite:///var/mlflow.db"
    # Breach probability at which a ticket is flagged "at risk" (0.3: ~55% precision, ~65% recall
    # on the synthetic test split; see ml/evaluation/report.md).
    sla_risk_threshold: float = 0.3

    # Simulated IT environment for approval-gated automation (ADR 0003).
    approval_ttl_hours: int = 24

    # Uploads
    storage_dir: str = "./var/storage"
    # "local": files only on disk. "database": also copied to PostgreSQL and restored on demand,
    # for hosts with a disk that is wiped on restart (Render free plan).
    storage_backend: Literal["local", "database"] = "local"
    max_upload_mb: int = 20

    # Demo seed (python -m nexops.seed --demo): SYNTHETIC demo users, tickets and KB articles.
    seed_demo_password: SecretStr | None = None
    # Production refuses demo data unless this is set on purpose (a public portfolio demo).
    allow_demo_data: bool = False

    @field_validator("database_url")
    @classmethod
    def _normalise_driver(cls, value: str) -> str:
        # Neon and most hosts give "postgresql://" or "postgres://"; use the psycopg 3 driver.
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    @property
    def refresh_cookie_secure(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.environment == Environment.PRODUCTION

    @property
    def gemini_state(self) -> IntegrationState:
        return (
            IntegrationState.CONFIGURED if self.gemini_api_key else IntegrationState.NOT_CONFIGURED
        )

    @property
    def llm_configured(self) -> bool:
        return bool(self.gemini_api_key) or bool(
            self.fallback_llm_base_url and self.fallback_llm_model
        )

    @property
    def smtp_state(self) -> IntegrationState:
        return IntegrationState.CONFIGURED if self.smtp_host else IntegrationState.NOT_CONFIGURED

    def validate_for_production(self) -> list[str]:
        """Return a list of problems that must be fixed before running in production."""
        problems: list[str] = []
        if self.jwt_secret.get_secret_value().startswith("dev-only"):
            problems.append("JWT_SECRET must be set to a strong random value")
        if len(self.jwt_secret.get_secret_value()) < 32:
            problems.append("JWT_SECRET must be at least 32 characters")
        if any(h in self.database_url for h in ("@localhost", "@127.0.0.1", "@[::1]")):
            problems.append("DATABASE_URL points to localhost")
        if any(o == "*" or o.startswith("http://") for o in self.cors_origins):
            problems.append("CORS_ORIGINS must list https origins only (no '*' or http)")
        if self.cookie_secure is False:
            problems.append("COOKIE_SECURE cannot be false in production")
        if not self.frontend_url.startswith("https://"):
            problems.append("FRONTEND_URL must use https")
        if self.edge_secret is not None and len(self.edge_secret.get_secret_value()) < 32:
            problems.append("EDGE_SECRET must be at least 32 characters")
        return problems

    @property
    def docs_enabled(self) -> bool:
        if self.api_docs_enabled is not None:
            return self.api_docs_enabled
        return self.environment != Environment.PRODUCTION


@lru_cache
def get_settings() -> Settings:
    return Settings()
