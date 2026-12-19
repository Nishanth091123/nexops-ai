"""/auth endpoints (operation IDs match docs/api/openapi.yaml)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Header, Request, Response, status

from nexops.api.deps import AppSettings, CurrentPrincipal, DbSession
from nexops.core import rate_limit
from nexops.core.config import Settings
from nexops.core.context import current_client_ip
from nexops.modules.audit.application import service as audit
from nexops.modules.identity.api.schemas import (
    CurrentUserOut,
    InvitationAccept,
    LoginRequest,
    PasswordChange,
    PasswordResetConfirm,
    PasswordResetRequest,
    ProfileUpdate,
    SessionOut,
    TokenResponse,
)
from nexops.modules.identity.application import auth_service
from nexops.modules.identity.application.serializers import current_user_out
from nexops.modules.identity.infrastructure.models import UserSession

router = APIRouter(prefix="/auth", tags=["Auth"])

REFRESH_COOKIE = "nexops_refresh"
COOKIE_PATH = "/api/v1/auth"


def _set_refresh_cookie(
    response: Response, issued: auth_service.IssuedTokens, settings: Settings
) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        issued.refresh_token,
        max_age=max(0, int((issued.refresh_expires_at - datetime.now(UTC)).total_seconds())),
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="strict",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="strict",
    )


@router.post("/login", operation_id="login")
def login(
    body: LoginRequest, response: Response, db: DbSession, settings: AppSettings
) -> TokenResponse:
    ip = current_client_ip() or "unknown"
    rate_limit.hit(f"login:ip:{ip}", limit=settings.login_rate_per_ip, window_seconds=300)
    rate_limit.hit(
        f"login:email:{body.email.lower()}", limit=settings.login_rate_per_email, window_seconds=300
    )
    issued = auth_service.login(db, settings, body.email, body.password)
    _set_refresh_cookie(response, issued, settings)
    return issued.response


@router.post("/refresh", operation_id="refreshToken")
def refresh(
    request: Request,
    response: Response,
    db: DbSession,
    settings: AppSettings,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> TokenResponse:
    rate_limit.hit(f"refresh:ip:{current_client_ip() or 'unknown'}", limit=60, window_seconds=60)
    issued = auth_service.refresh(db, settings, request.cookies.get(REFRESH_COOKIE), x_csrf_token)
    _set_refresh_cookie(response, issued, settings)
    return issued.response


@router.post("/logout", operation_id="logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(principal: CurrentPrincipal, db: DbSession, settings: AppSettings) -> Response:
    auth_service.logout(db, principal.user, principal.session_id)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_refresh_cookie(response, settings)
    return response


@router.get("/me", operation_id="getCurrentUser")
def get_me(principal: CurrentPrincipal) -> CurrentUserOut:
    return current_user_out(principal.user, principal.permissions)


@router.patch("/me", operation_id="updateProfile")
def update_me(body: ProfileUpdate, principal: CurrentPrincipal, db: DbSession) -> CurrentUserOut:
    user = principal.user
    before = {"full_name": user.full_name, "job_title": user.job_title, "phone": user.phone}
    changes = body.model_dump(exclude_unset=True)
    if "full_name" in changes and changes["full_name"] is not None:
        user.full_name = changes["full_name"].strip()
    if "job_title" in changes:
        user.job_title = changes["job_title"]
    if "phone" in changes:
        user.phone = changes["phone"]
    after = {"full_name": user.full_name, "job_title": user.job_title, "phone": user.phone}
    audit.record(
        db,
        tenant_id=user.tenant_id,
        actor_id=user.id,
        action="user.profile_updated",
        entity_type="user",
        entity_id=user.id,
        before=before,
        after=after,
    )
    db.commit()
    return current_user_out(user, principal.permissions)


@router.post(
    "/password/change", operation_id="changePassword", status_code=status.HTTP_204_NO_CONTENT
)
def change_password(body: PasswordChange, principal: CurrentPrincipal, db: DbSession) -> Response:
    rate_limit.hit(f"pwchange:{principal.id}", limit=10, window_seconds=900)
    auth_service.change_password(
        db, principal.user, principal.session_id, body.current_password, body.new_password
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/password-reset/request",
    operation_id="requestPasswordReset",
    status_code=status.HTTP_202_ACCEPTED,
)
def request_password_reset(
    body: PasswordResetRequest, db: DbSession, settings: AppSettings
) -> Response:
    rate_limit.hit(f"pwreset:ip:{current_client_ip() or 'unknown'}", limit=10, window_seconds=900)
    rate_limit.hit(f"pwreset:email:{body.email.lower()}", limit=3, window_seconds=3600)
    auth_service.request_password_reset(db, settings, body.email)
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post(
    "/password-reset/confirm",
    operation_id="confirmPasswordReset",
    status_code=status.HTTP_204_NO_CONTENT,
)
def confirm_password_reset(body: PasswordResetConfirm, db: DbSession) -> Response:
    rate_limit.hit(f"pwconfirm:ip:{current_client_ip() or 'unknown'}", limit=20, window_seconds=900)
    auth_service.confirm_password_reset(db, body.token, body.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/invitations/accept", operation_id="acceptInvitation")
def accept_invitation(
    body: InvitationAccept, response: Response, db: DbSession, settings: AppSettings
) -> TokenResponse:
    rate_limit.hit(f"invite:ip:{current_client_ip() or 'unknown'}", limit=20, window_seconds=900)
    issued = auth_service.accept_invitation(db, settings, body.token, body.full_name, body.password)
    _set_refresh_cookie(response, issued, settings)
    return issued.response


@router.get("/sessions", operation_id="listMySessions")
def list_sessions(principal: CurrentPrincipal, db: DbSession) -> list[SessionOut]:
    current = db.get(UserSession, principal.session_id)
    family = current.family_id if current else None
    return [
        SessionOut(
            id=s.id,
            user_agent=s.user_agent,
            ip_address=str(s.ip_address) if s.ip_address else None,
            created_at=s.created_at,
            last_used_at=s.last_used_at,
            current=s.family_id == family,
        )
        for s in auth_service.list_sessions(db, principal.user)
    ]


@router.delete(
    "/sessions/{session_id}", operation_id="revokeSession", status_code=status.HTTP_204_NO_CONTENT
)
def revoke_session(session_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession) -> Response:
    auth_service.revoke_session(db, principal.user, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
