"""Shared FastAPI dependencies: database session, authenticated principal and RBAC checks."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexops.core import rate_limit
from nexops.core.config import Settings, get_settings
from nexops.core.errors import Forbidden, Unauthorized
from nexops.core.security import decode_access_token
from nexops.db.session import get_session
from nexops.modules.identity.application.permissions import effective_permissions
from nexops.modules.identity.application.principal import Principal
from nexops.modules.identity.infrastructure.models import User, UserSession

DbSession = Annotated[Session, Depends(get_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def get_principal(request: Request, db: DbSession, settings: AppSettings) -> Principal:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise Unauthorized("Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    claims = decode_access_token(token.strip(), settings)
    if claims is None:
        raise Unauthorized("Your session has expired. Sign in again.", code="token_invalid")

    session = db.scalar(
        select(UserSession).where(
            UserSession.id == claims.session_id,
            UserSession.user_id == claims.user_id,
            UserSession.tenant_id == claims.tenant_id,
        )
    )
    now = datetime.now(UTC)
    # Rotation revokes the old row, so only the newest access token of a session stays usable;
    # logout, password change and refresh-token reuse revoke the session at once.
    if session is None or session.expires_at <= now or session.revoked_at is not None:
        raise Unauthorized("Your session has ended. Sign in again.", code="session_revoked")

    user = db.get(User, claims.user_id)
    if user is None or user.tenant_id != claims.tenant_id or user.status != "active":
        raise Unauthorized("This account is not active.", code="account_inactive")
    request.state.user_id = str(user.id)
    rate_limit.hit(
        f"api:user:{user.id}", limit=settings.api_rate_per_minute_user, window_seconds=60
    )
    return Principal(
        user=user, session_id=session.id, permissions=effective_permissions(db, user.id)
    )


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


def require(*permissions: str) -> Callable[[Principal], Principal]:
    """Dependency factory: the caller needs at least one of ``permissions``."""

    def _check(principal: CurrentPrincipal) -> Principal:
        if not principal.can(*permissions):
            raise Forbidden("You do not have permission to do this.")
        return principal

    return _check


__all__ = ["AppSettings", "CurrentPrincipal", "DbSession", "Principal", "get_principal", "require"]
