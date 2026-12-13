"""FastAPI application factory: middleware, error handling and the module routers."""

from __future__ import annotations

import ipaddress
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from nexops.api import health
from nexops.core.config import Environment, get_settings
from nexops.core.context import set_request_context
from nexops.core.errors import install_error_handlers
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

API_PREFIX = "/api/v1"
REQUEST_ID_HEADER = "X-Request-ID"
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
API_CSP = "default-src 'none'; frame-ancestors 'none'"


def _client_ip(request: Request, trust_proxy: bool) -> str | None:
    """Client IP for audit and rate limits; anything that is not a valid IP becomes None."""
    candidate = request.client.host if request.client else None
    if trust_proxy and (forwarded := request.headers.get("X-Forwarded-For", "")):
        candidate = forwarded.split(",")[0].strip()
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

    app = FastAPI(
        title=settings.app_name,
        version="0.5.0",
        docs_url=f"{API_PREFIX}/docs",
        openapi_url=f"{API_PREFIX}/openapi.json",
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
        set_request_context(
            rid,
            _client_ip(request, settings.trust_proxy_headers),
            request.headers.get("User-Agent"),
        )
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = rid
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if not request.url.path.startswith(f"{API_PREFIX}/docs"):
            response.headers.setdefault("Content-Security-Policy", API_CSP)
        if settings.environment == Environment.PRODUCTION:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
            )
        return response

    for router in (
        health.router,
        auth_routes.router,
        identity_admin_routes.router,
        ticket_routes.router,
        analytics_routes.router,
        admin_routes.router,
        audit_routes.router,
        notification_routes.router,
        intelligence_routes.router,
        kb_routes.router,
        copilot_routes.router,
        prediction_routes.router,
        automation_routes.router,
    ):
        app.include_router(router, prefix=API_PREFIX)
    return app


app = create_app()
