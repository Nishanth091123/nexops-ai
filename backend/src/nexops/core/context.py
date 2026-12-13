"""Per-request context (request ID, client IP) available to services such as the audit log."""

from __future__ import annotations

from contextvars import ContextVar

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_client_ip: ContextVar[str | None] = ContextVar("client_ip", default=None)
_user_agent: ContextVar[str | None] = ContextVar("user_agent", default=None)


def set_request_context(request_id: str, client_ip: str | None, user_agent: str | None) -> None:
    _request_id.set(request_id)
    _client_ip.set(client_ip)
    _user_agent.set(user_agent[:400] if user_agent else None)


def current_request_id() -> str:
    return _request_id.get() or "-"


def current_client_ip() -> str | None:
    return _client_ip.get()


def current_user_agent() -> str | None:
    return _user_agent.get()
