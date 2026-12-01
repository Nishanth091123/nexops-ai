"""FastAPI application factory. Routers are added module by module as each one is built."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from nexops.api import health
from nexops.core.config import Environment, get_settings

API_PREFIX = "/api/v1"
REQUEST_ID_HEADER = "X-Request-ID"


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.environment == Environment.PRODUCTION and (
        problems := settings.validate_for_production()
    ):
        raise RuntimeError("Refusing to start in production: " + "; ".join(problems))

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        docs_url=f"{API_PREFIX}/docs",
        openapi_url=f"{API_PREFIX}/openapi.json",
    )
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
        expose_headers=[REQUEST_ID_HEADER],
    )

    @app.middleware("http")
    async def request_id(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Accept a caller's ID only if it looks like a UUID, so log lines cannot be injected.
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        try:
            rid = str(uuid.UUID(incoming))
        except ValueError:
            rid = str(uuid.uuid4())
        request.state.request_id = rid
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = rid
        return response

    app.include_router(health.router, prefix=API_PREFIX)
    return app


app = create_app()
