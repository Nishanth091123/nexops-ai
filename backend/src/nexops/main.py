"""FastAPI application factory: middleware, error handling and the module routers."""

from __future__ import annotations

import hmac
import ipaddress
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from nexops.api import health
from nexops.core import rate_limit
from nexops.core.body_limit import BodySizeLimitMiddleware
from nexops.core.config import Environment, get_settings
from nexops.core.context import set_request_context
from nexops.core.errors import TooManyRequests, error_body, install_error_handlers
from nexops.modules.admin.api import routes as admin_routes
from nexops.modules.analytics.api import routes as analytics_routes
from nexops.modules.audit.api import routes as audit_routes
from nexops.modules.automation.api import routes as automation_routes
from nexops.modules.copilot.api import routes as copilot_routes
from nexops.modules.identity.api import admin_routes as identity_admin_routes
from nexops.modules.identity.api import auth_routes
from nexops.modules.knowledge.api import routes as kb_routes
from nexops.modules.notifications.api import routes as notification_routes
from nexops.modules.predictions.api import routes as prediction_routes
from nexops.modules.tickets.api import intelligence_routes
from nexops.modules.tickets.api import routes as ticket_routes
from nexops.modules.tickets.api import work_routes as ticket_work_routes

API_PREFIX = "/api/v1"
REQUEST_ID_HEADER = "X-Request-ID"
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
API_CSP = "default-src 'none'; frame-ancestors 'none'"
# Liveness/readiness probes are never rate limited, so a busy client cannot fail health checks.
UNLIMITED_PATHS = (f"{API_PREFIX}/health",)
NOT_ALLOWED = "The request contains values that are not allowed."
EDGE_SECRET_HEADER = "X-Edge-Secret"  # noqa: S105 - a header name, not a secret


ROUTERS = (
    health.router,
    auth_routes.router,
    identity_admin_routes.router,
    ticket_routes.router,
    ticket_work_routes.router,
    analytics_routes.router,
    admin_routes.router,
    audit_routes.router,
    notification_routes.router,
    intelligence_routes.router,
    kb_routes.router,
    copilot_routes.router,
    prediction_routes.router,
    automation_routes.router,
)


def _has_nul(query: str) -> bool:
    """NUL bytes are never valid input and PostgreSQL text columns cannot hold them."""
    return "%00" in query or "\x00" in query


def _client_ip(request: Request, trust_proxy: bool, hops: int = 1) -> str | None:
    """Client IP for audit and rate limits; anything that is not a valid IP becomes None.

    Behind trusted proxies, each one appends the address it saw to X-Forwarded-For, so the real
    client is ``hops`` entries from the right. Entries further left are client-supplied and
    ignored: taking the first entry would let anyone dodge rate limits with a fake header.
    """
    candidate = request.client.host if request.client else None
    if trust_proxy and (forwarded := request.headers.get("X-Forwarded-For", "")):
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            candidate = parts[-hops] if len(parts) >= hops else parts[0]
    try:
        return str(ipaddress.ip_address(candidate)) if candidate else None
    except ValueError:
        return None


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.environment == Environment.PRODUCTION and (
        problems := settings.validate_for_production()
    ):
        raise RuntimeError("Refusing to start in production: " + "; ".join(problems))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if settings.in_process_scheduler:
            from nexops.worker import scheduler

            scheduler.start()
            yield
            scheduler.stop()
        else:
            yield

    edge_secret = settings.edge_secret.get_secret_value() if settings.edge_secret else None

    app = FastAPI(
        lifespan=lifespan,
        title=settings.app_name,
        version="0.5.0",
        docs_url=f"{API_PREFIX}/docs" if settings.docs_enabled else None,
        openapi_url=f"{API_PREFIX}/openapi.json" if settings.docs_enabled else None,
        redoc_url=None,
    )
    install_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-CSRF-Token",
            "Idempotency-Key",
            REQUEST_ID_HEADER,
        ],
        expose_headers=[REQUEST_ID_HEADER, "Retry-After", "Content-Disposition"],
    )
    app.add_middleware(
        BodySizeLimitMiddleware,
        json_limit=settings.max_json_body_kb * 1024,
        # multipart framing adds a little on top of the file itself
        upload_limit=settings.max_upload_mb * 1024 * 1024 + 64 * 1024,
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Accept a caller's ID only if it looks like a UUID, so log lines cannot be injected.
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        try:
            rid = str(uuid.UUID(incoming))
        except ValueError:
            rid = str(uuid.uuid4())
        request.state.request_id = rid
        ip = _client_ip(request, settings.trust_proxy_headers, settings.trusted_proxy_hops)
        set_request_context(rid, ip, request.headers.get("User-Agent"))
        response: Response
        if (
            edge_secret
            and not request.url.path.startswith(UNLIMITED_PATHS)
            and not hmac.compare_digest(
                request.headers.get(EDGE_SECRET_HEADER, "").encode(), edge_secret.encode()
            )
        ):
            # Only the edge proxy knows the secret: direct calls to the API host are refused.
            response = JSONResponse(
                error_body("forbidden", "Use the NexOps AI web address."), status_code=403
            )
            response.headers[REQUEST_ID_HEADER] = rid
            return response
        try:
            if request.method != "OPTIONS" and not request.url.path.startswith(UNLIMITED_PATHS):
                rate_limit.hit(
                    f"api:ip:{ip or 'unknown'}",
                    limit=settings.api_rate_per_minute_ip,
                    window_seconds=60,
                )
        except TooManyRequests as exc:
            response = JSONResponse(
                error_body(exc.code, exc.message), status_code=exc.status_code, headers=exc.headers
            )
        else:
            if _has_nul(request.url.query):
                response = JSONResponse(
                    error_body(
                        "validation_error", "The request contains values that are not allowed."
                    ),
                    status_code=422,
                )
            else:
                response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = rid
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        # API answers carry tokens and personal data: never store them in shared caches.
        response.headers.setdefault("Cache-Control", "no-store")
        if not request.url.path.startswith(f"{API_PREFIX}/docs"):
            response.headers.setdefault("Content-Security-Policy", API_CSP)
        if settings.environment == Environment.PRODUCTION:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
            )
        return response

    for router in ROUTERS:
        app.include_router(router, prefix=API_PREFIX)
    return app


app = create_app()
