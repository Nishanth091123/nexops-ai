"""Authentication use cases: login, refresh rotation, logout, passwords, invitations, sessions.

Security properties (docs/adr/0006-authentication.md):
- generic "email or password is incorrect" errors and constant-time verification;
- account lockout after repeated failures, plus IP/email rate limits at the API layer;
- refresh tokens are opaque, stored hashed, rotated on every use, and reuse of an old token
  revokes the whole session family (token theft detection);
- password change/reset revokes other sessions; every security event is audited.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from nexops.core.config import Settings
from nexops.core.context import current_client_ip, current_user_agent
from nexops.core.errors import AppError, Locked, NotFound, Unauthorized
from nexops.core.mailer import send_email
from nexops.core.security import (
    AccessClaims,
    create_access_token,
    csrf_matches,
    csrf_token_for,
    hash_password,
    hash_token,
    needs_rehash,
    new_opaque_token,
    password_problems,
    verify_password,
)
from nexops.modules.audit.application import service as audit
from nexops.modules.identity.api.schemas import TokenResponse
from nexops.modules.identity.application.permissions import effective_permissions
from nexops.modules.identity.application.serializers import current_user_out
from nexops.modules.identity.infrastructure.models import (
    Invitation,
    PasswordResetToken,
    Tenant,
    User,
    UserSession,
)

INVALID_LOGIN = "Email or password is incorrect."


@dataclass(frozen=True)
class IssuedTokens:
    response: TokenResponse
    refresh_token: str
    refresh_expires_at: datetime


def _now() -> datetime:
    return datetime.now(UTC)


def default_tenant(db: Session, settings: Settings) -> Tenant:
    tenant = db.scalar(select(Tenant).where(Tenant.slug == settings.default_tenant_slug))
    if tenant is None or not tenant.is_active:
        raise AppError(
            "The workspace is not set up yet. Run the seed command first.",
            code="tenant_not_configured",
            status_code=503,
        )
    return tenant


def find_user_by_email(db: Session, tenant_id: uuid.UUID, email: str) -> User | None:
    return db.scalar(
        select(User).where(User.tenant_id == tenant_id, func.lower(User.email) == email.lower())
    )


def ensure_password_ok(password: str, *, email: str, name: str | None) -> None:
    problems = password_problems(password, email=email, name=name)
    if problems:
        raise AppError(
            "Choose a stronger password.",
            code="weak_password",
            details=[{"field": "password", "issue": p} for p in problems],
        )


def _start_session(
    db: Session, user: User, settings: Settings, family_id: uuid.UUID | None = None
) -> tuple[UserSession, str]:
    token = new_opaque_token()
    session = UserSession(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        user_id=user.id,
        refresh_token_hash=hash_token(token),
        family_id=family_id or uuid.uuid4(),
        user_agent=current_user_agent(),
        ip_address=current_client_ip(),
        expires_at=_now() + timedelta(days=settings.refresh_token_days),
        last_used_at=_now(),
    )
    db.add(session)
    return session, token


def _issue(
    db: Session, user: User, session: UserSession, refresh: str, settings: Settings
) -> IssuedTokens:
    access, ttl = create_access_token(
        AccessClaims(user_id=user.id, tenant_id=user.tenant_id, session_id=session.id), settings
    )
    response = TokenResponse(
        access_token=access,
        expires_in=ttl,
        csrf_token=csrf_token_for(session.family_id, settings),
        user=current_user_out(user, effective_permissions(db, user.id)),
    )
    return IssuedTokens(response, refresh, session.expires_at)


def revoke_family(db: Session, family_id: uuid.UUID) -> None:
    db.execute(
        update(UserSession)
        .where(UserSession.family_id == family_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


def revoke_all_sessions(
    db: Session, user_id: uuid.UUID, *, keep_family: uuid.UUID | None = None
) -> None:
    stmt = update(UserSession).where(
        UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
    )
    if keep_family is not None:
        stmt = stmt.where(UserSession.family_id != keep_family)
    db.execute(stmt.values(revoked_at=_now()))


def login(db: Session, settings: Settings, email: str, password: str) -> IssuedTokens:
    tenant = default_tenant(db, settings)
    user = find_user_by_email(db, tenant.id, email)
    now = _now()
    if user is not None and user.locked_until is not None and user.locked_until > now:
        minutes = max(1, int((user.locked_until - now).total_seconds() // 60) + 1)
        raise Locked(f"Too many failed sign-in attempts. Try again in {minutes} minutes.")

    if not verify_password(password, user.password_hash if user else None) or user is None:
        if user is not None:
            user.failed_login_count += 1
            locked = user.failed_login_count >= settings.max_failed_logins
            if locked:
                user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
                user.failed_login_count = 0
            audit.record(
                db,
                tenant_id=tenant.id,
                actor_id=user.id,
                action="auth.account_locked" if locked else "auth.login_failed",
                entity_type="user",
                entity_id=user.id,
            )
            db.commit()
        raise Unauthorized(INVALID_LOGIN, code="invalid_credentials")

    if user.status != "active":
        raise Unauthorized(
            "This account is not active. Contact your IT administrator.", code="account_inactive"
        )

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    session, refresh = _start_session(db, user, settings)
    audit.record(
        db,
        tenant_id=tenant.id,
        actor_id=user.id,
        action="auth.login",
        entity_type="session",
        entity_id=session.id,
    )
    db.commit()
    return _issue(db, user, session, refresh, settings)


def refresh(
    db: Session, settings: Settings, refresh_token: str | None, csrf: str | None
) -> IssuedTokens:
    if not refresh_token:
        raise Unauthorized("Sign in to continue.", code="no_refresh_token")
    session = db.scalar(
        select(UserSession).where(UserSession.refresh_token_hash == hash_token(refresh_token))
    )
    if session is None:
        raise Unauthorized("Sign in to continue.", code="invalid_refresh_token")
    if session.revoked_at is not None:
        if session.replaced_by_id is not None:
            # An already-rotated token was presented again: assume theft, end the whole family.
            revoke_family(db, session.family_id)
            audit.record(
                db,
                tenant_id=session.tenant_id,
                actor_id=session.user_id,
                action="auth.refresh_token_reuse",
                entity_type="session",
                entity_id=session.id,
            )
            db.commit()
        raise Unauthorized("Your session has ended. Sign in again.", code="session_revoked")
    if session.expires_at <= _now():
        raise Unauthorized("Your session has expired. Sign in again.", code="session_expired")
    if not csrf_matches(csrf, session.family_id, settings):
        raise Unauthorized("Missing or invalid CSRF token.", code="csrf_failed")
    user = db.get(User, session.user_id)
    if user is None or user.status != "active":
        revoke_family(db, session.family_id)
        db.commit()
        raise Unauthorized("This account is not active.", code="account_inactive")

    new_session, token = _start_session(db, user, settings, family_id=session.family_id)
    # Keep the original expiry: rotation does not extend a session beyond its lifetime.
    new_session.expires_at = session.expires_at
    db.flush()
    session.revoked_at = _now()
    session.replaced_by_id = new_session.id
    db.commit()
    return _issue(db, user, new_session, token, settings)


def logout(db: Session, user: User, session_id: uuid.UUID) -> None:
    session = db.get(UserSession, session_id)
    if session is not None:
        revoke_family(db, session.family_id)
        audit.record(
            db,
            tenant_id=user.tenant_id,
            actor_id=user.id,
            action="auth.logout",
            entity_type="session",
            entity_id=session.id,
        )
    db.commit()


def change_password(db: Session, user: User, session_id: uuid.UUID, current: str, new: str) -> None:
    if not verify_password(current, user.password_hash):
        raise AppError("The current password is incorrect.", code="invalid_current_password")
    if verify_password(new, user.password_hash):
        raise AppError("Choose a password you have not used here before.", code="password_reused")
    ensure_password_ok(new, email=user.email, name=user.full_name)
    user.password_hash = hash_password(new)
    session = db.get(UserSession, session_id)
    revoke_all_sessions(db, user.id, keep_family=session.family_id if session else None)
    audit.record(
        db,
        tenant_id=user.tenant_id,
        actor_id=user.id,
        action="auth.password_changed",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()


def request_password_reset(db: Session, settings: Settings, email: str) -> None:
    tenant = default_tenant(db, settings)
    user = find_user_by_email(db, tenant.id, email)
    if user is None or user.status != "active":
        return  # same response either way: do not reveal whether the account exists
    token = new_opaque_token()
    db.add(
        PasswordResetToken(
            tenant_id=tenant.id,
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=_now() + timedelta(minutes=settings.password_reset_minutes),
        )
    )
    audit.record(
        db,
        tenant_id=tenant.id,
        actor_id=user.id,
        actor_type="system",
        action="auth.password_reset_requested",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()
    link = f"{settings.frontend_url.rstrip('/')}/reset-password?token={token}"
    send_email(
        user.email,
        "Reset your PraganyaDesk AI password",
        f"Hello {user.full_name},\n\nUse this link within {settings.password_reset_minutes} "
        f"minutes to set a new password:\n{link}\n\n"
        "If you did not ask for this, ignore this email.",
        settings,
    )


def confirm_password_reset(db: Session, token: str, new_password: str) -> None:
    row = db.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_token(token))
    )
    if row is None or row.used_at is not None or row.expires_at <= _now():
        raise AppError("This reset link is invalid or has expired.", code="invalid_token")
    user = db.get(User, row.user_id)
    if user is None or user.status != "active":
        raise AppError("This reset link is invalid or has expired.", code="invalid_token")
    ensure_password_ok(new_password, email=user.email, name=user.full_name)
    user.password_hash = hash_password(new_password)
    user.failed_login_count = 0
    user.locked_until = None
    row.used_at = _now()
    revoke_all_sessions(db, user.id)
    audit.record(
        db,
        tenant_id=user.tenant_id,
        actor_id=user.id,
        action="auth.password_reset",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()


def accept_invitation(
    db: Session, settings: Settings, token: str, full_name: str, password: str
) -> IssuedTokens:
    invitation = db.scalar(select(Invitation).where(Invitation.token_hash == hash_token(token)))
    if invitation is None or invitation.accepted_at is not None or invitation.expires_at <= _now():
        raise AppError("This invitation is invalid or has expired.", code="invalid_token")
    user = db.get(User, invitation.user_id)
    if user is None or user.status != "invited":
        raise AppError("This invitation is invalid or has expired.", code="invalid_token")
    ensure_password_ok(password, email=user.email, name=full_name)
    user.full_name = full_name.strip()
    user.password_hash = hash_password(password)
    user.status = "active"
    user.last_login_at = _now()
    invitation.accepted_at = _now()
    session, refresh_token = _start_session(db, user, settings)
    audit.record(
        db,
        tenant_id=user.tenant_id,
        actor_id=user.id,
        action="auth.invitation_accepted",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()
    return _issue(db, user, session, refresh_token, settings)


def list_sessions(db: Session, user: User) -> list[UserSession]:
    return list(
        db.scalars(
            select(UserSession)
            .where(
                UserSession.user_id == user.id,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > _now(),
            )
            .order_by(UserSession.created_at.desc())
        )
    )


def revoke_session(db: Session, user: User, session_id: uuid.UUID) -> None:
    session = db.get(UserSession, session_id)
    if session is None or session.user_id != user.id or session.revoked_at is not None:
        raise NotFound("Session not found.")
    revoke_family(db, session.family_id)
    audit.record(
        db,
        tenant_id=user.tenant_id,
        actor_id=user.id,
        action="auth.session_revoked",
        entity_type="session",
        entity_id=session.id,
    )
    db.commit()
