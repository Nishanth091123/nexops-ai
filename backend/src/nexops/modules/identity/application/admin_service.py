"""User, role and department administration."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from nexops.core.config import Settings
from nexops.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from nexops.core.mailer import send_email
from nexops.core.pagination import decode_cursor, encode_cursor
from nexops.core.security import hash_token, new_opaque_token
from nexops.modules.audit.application import service as audit
from nexops.modules.identity.api.schemas import (
    DepartmentInput,
    InviteRequest,
    RoleInput,
    UserUpdate,
)
from nexops.modules.identity.application.auth_service import revoke_all_sessions
from nexops.modules.identity.domain.constants import BuiltInRole
from nexops.modules.identity.domain.constants import Permission as PermissionCode
from nexops.modules.identity.infrastructure.models import (
    Department,
    Invitation,
    Permission,
    Role,
    User,
    user_roles,
)


def _roles_by_keys(db: Session, tenant_id: uuid.UUID, keys: list[str]) -> list[Role]:
    roles = list(db.scalars(select(Role).where(Role.tenant_id == tenant_id, Role.key.in_(keys))))
    missing = sorted(set(keys) - {r.key for r in roles})
    if missing:
        raise ValidationFailed(
            "Unknown role.",
            details=[{"field": "role_keys", "issue": f"unknown role {k!r}"} for k in missing],
        )
    return roles


def _department(
    db: Session, tenant_id: uuid.UUID, department_id: uuid.UUID | None
) -> Department | None:
    if department_id is None:
        return None
    dept = db.get(Department, department_id)
    if dept is None or dept.tenant_id != tenant_id:
        raise ValidationFailed(
            "Unknown department.", details=[{"field": "department_id", "issue": "not found"}]
        )
    return dept


def list_users(
    db: Session,
    tenant_id: uuid.UUID,
    *,
    q: str | None,
    role: str | None,
    status: str | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[User], str | None]:
    stmt = select(User).where(User.tenant_id == tenant_id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.full_name.ilike(like), User.email.ilike(like)))
    if status:
        stmt = stmt.where(User.status == status)
    if role:
        stmt = stmt.where(
            User.id.in_(
                select(user_roles.c.user_id)
                .join(Role, Role.id == user_roles.c.role_id)
                .where(Role.key == role)
            )
        )
    after = decode_cursor(cursor, 2)
    if after:
        stmt = stmt.where(
            or_(
                User.full_name > after[0],
                (User.full_name == after[0]) & (User.id > uuid.UUID(after[1])),
            )
        )
    rows = list(db.scalars(stmt.order_by(User.full_name, User.id).limit(limit + 1)))
    next_cursor = (
        encode_cursor([rows[limit - 1].full_name, str(rows[limit - 1].id)])
        if len(rows) > limit
        else None
    )
    return rows[:limit], next_cursor


def get_user(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id)
    if user is None or user.tenant_id != tenant_id:
        raise NotFound("User not found.")
    return user


def invite_user(db: Session, settings: Settings, actor: User, body: InviteRequest) -> User:
    email = body.email.lower()
    exists = db.scalar(
        select(User.id).where(User.tenant_id == actor.tenant_id, func.lower(User.email) == email)
    )
    if exists:
        raise Conflict("A user with this email already exists.", code="email_taken")
    roles = _roles_by_keys(db, actor.tenant_id, body.role_keys)
    dept = _department(db, actor.tenant_id, body.department_id)
    user = User(
        id=uuid.uuid4(),
        tenant_id=actor.tenant_id,
        email=email,
        full_name=body.full_name.strip(),
        status="invited",
        department_id=dept.id if dept else None,
        roles=roles,
    )
    db.add(user)
    db.flush()
    token = _new_invitation(db, settings, actor, user)
    audit.record(
        db,
        tenant_id=actor.tenant_id,
        actor_id=actor.id,
        action="user.invited",
        entity_type="user",
        entity_id=user.id,
        after={"email": email, "roles": sorted(body.role_keys)},
    )
    db.commit()
    _send_invitation(settings, actor, user, token)
    return user


def resend_invitation(db: Session, settings: Settings, actor: User, user_id: uuid.UUID) -> User:
    """Send a fresh invitation link; every earlier link for this user stops working."""
    user = get_user(db, actor.tenant_id, user_id)
    if user.status != "invited":
        raise Conflict(
            "Only users who have not accepted their invitation yet can get a new one.",
            code="not_invited",
        )
    now = datetime.now(UTC)
    revoked = 0
    for old in db.scalars(
        select(Invitation).where(
            Invitation.user_id == user.id,
            Invitation.accepted_at.is_(None),
            Invitation.expires_at > now,
        )
    ):
        old.expires_at = now
        revoked += 1
    token = _new_invitation(db, settings, actor, user)
    audit.record(
        db,
        tenant_id=actor.tenant_id,
        actor_id=actor.id,
        action="user.invitation_resent",
        entity_type="user",
        entity_id=user.id,
        after={"email": user.email, "previous_links_revoked": revoked},
    )
    db.commit()
    _send_invitation(settings, actor, user, token)
    return user


def _new_invitation(db: Session, settings: Settings, actor: User, user: User) -> str:
    token = new_opaque_token()
    db.add(
        Invitation(
            tenant_id=actor.tenant_id,
            user_id=user.id,
            invited_by_id=actor.id,
            token_hash=hash_token(token),
            expires_at=datetime.now(UTC) + timedelta(days=settings.invitation_days),
        )
    )
    return token


def _send_invitation(settings: Settings, actor: User, user: User, token: str) -> None:
    link = f"{settings.frontend_url.rstrip('/')}/accept-invite?token={token}"
    send_email(
        user.email,
        "You are invited to PraganyaDesk AI",
        f"Hello {user.full_name},\n\n{actor.full_name} invited you to PraganyaDesk AI. "
        f"Set your password within {settings.invitation_days} days using this link:\n{link}\n",
        settings,
    )


def update_user(
    db: Session,
    actor: User,
    actor_permissions: frozenset[str],
    user_id: uuid.UUID,
    body: UserUpdate,
) -> User:
    user = get_user(db, actor.tenant_id, user_id)
    fields = body.model_fields_set
    before = {
        "full_name": user.full_name,
        "status": user.status,
        "roles": sorted(r.key for r in user.roles),
        "department_id": str(user.department_id) if user.department_id else None,
    }
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
    if "department_id" in fields:
        dept = _department(db, actor.tenant_id, body.department_id)
        user.department_id = dept.id if dept else None
    if body.role_keys is not None:
        roles = _roles_by_keys(db, actor.tenant_id, body.role_keys)
        if (
            user.id == actor.id
            and BuiltInRole.IT_ADMIN.value not in {r.key for r in roles}
            and any(r.key == BuiltInRole.IT_ADMIN.value for r in user.roles)
        ):
            raise Conflict("You cannot remove your own administrator role.", code="self_lockout")
        user.roles = roles
    if body.status is not None and body.status != user.status:
        if user.id == actor.id:
            raise Conflict("You cannot disable your own account.", code="self_lockout")
        if user.status == "invited" and body.status == "active":
            raise Conflict(
                "An invited user becomes active by accepting the invitation.", code="invalid_status"
            )
        user.status = body.status
        if body.status == "disabled":
            revoke_all_sessions(db, user.id)
    after = {
        "full_name": user.full_name,
        "status": user.status,
        "roles": sorted(r.key for r in user.roles),
        "department_id": str(user.department_id) if user.department_id else None,
    }
    audit.record(
        db,
        tenant_id=actor.tenant_id,
        actor_id=actor.id,
        action="user.updated",
        entity_type="user",
        entity_id=user.id,
        before=before,
        after=after,
    )
    db.commit()
    db.refresh(user)
    return user


def list_roles(db: Session, tenant_id: uuid.UUID) -> list[Role]:
    return list(
        db.scalars(
            select(Role)
            .where(Role.tenant_id == tenant_id)
            .order_by(Role.is_system.desc(), Role.name)
        )
    )


def _permissions(db: Session, codes: list[str]) -> list[Permission]:
    perms = list(db.scalars(select(Permission).where(Permission.code.in_(codes))))
    missing = sorted(set(codes) - {p.code for p in perms})
    if missing:
        raise ValidationFailed(
            "Unknown permission.",
            details=[
                {"field": "permissions", "issue": f"unknown permission {c!r}"} for c in missing
            ],
        )
    return perms


def create_role(db: Session, actor: User, body: RoleInput) -> Role:
    if db.scalar(select(Role.id).where(Role.tenant_id == actor.tenant_id, Role.key == body.key)):
        raise Conflict("A role with this key already exists.", code="role_exists")
    role = Role(
        tenant_id=actor.tenant_id,
        key=body.key,
        name=body.name.strip(),
        description=body.description,
        is_system=False,
        permissions=_permissions(db, body.permissions),
    )
    db.add(role)
    db.flush()
    audit.record(
        db,
        tenant_id=actor.tenant_id,
        actor_id=actor.id,
        action="role.created",
        entity_type="role",
        entity_id=role.id,
        after={"key": role.key, "permissions": sorted(body.permissions)},
    )
    db.commit()
    return role


def update_role(db: Session, actor: User, role_id: uuid.UUID, body: RoleInput) -> Role:
    role = db.get(Role, role_id)
    if role is None or role.tenant_id != actor.tenant_id:
        raise NotFound("Role not found.")
    perms = _permissions(db, body.permissions)
    before = {
        "key": role.key,
        "name": role.name,
        "permissions": sorted(p.code for p in role.permissions),
    }
    if role.is_system:
        if body.key != role.key or body.name != role.name:
            raise Forbidden("Built-in roles cannot be renamed.", code="system_role")
        removed = set(before["permissions"]) - set(body.permissions)
        if removed:
            raise Forbidden("Built-in roles cannot lose permissions.", code="system_role")
    elif body.key != role.key and db.scalar(
        select(Role.id).where(Role.tenant_id == actor.tenant_id, Role.key == body.key)
    ):
        raise Conflict("A role with this key already exists.", code="role_exists")
    role.key, role.name, role.description, role.permissions = (
        body.key,
        body.name.strip(),
        body.description,
        perms,
    )
    audit.record(
        db,
        tenant_id=actor.tenant_id,
        actor_id=actor.id,
        action="role.updated",
        entity_type="role",
        entity_id=role.id,
        before=before,
        after={"key": role.key, "name": role.name, "permissions": sorted(body.permissions)},
    )
    db.commit()
    return role


def list_permissions(db: Session) -> list[Permission]:
    return list(db.scalars(select(Permission).order_by(Permission.code)))


def list_departments(db: Session, tenant_id: uuid.UUID) -> list[Department]:
    return list(
        db.scalars(
            select(Department).where(Department.tenant_id == tenant_id).order_by(Department.name)
        )
    )


def create_department(db: Session, actor: User, body: DepartmentInput) -> Department:
    dept = Department(
        tenant_id=actor.tenant_id, name=body.name.strip(), description=body.description
    )
    db.add(dept)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict(
            "A department with this name already exists.", code="department_exists"
        ) from exc
    audit.record(
        db,
        tenant_id=actor.tenant_id,
        actor_id=actor.id,
        action="department.created",
        entity_type="department",
        entity_id=dept.id,
        after={"name": dept.name},
    )
    db.commit()
    return dept


ALL_PERMISSION_CODES = frozenset(p.value for p in PermissionCode)
