"""Map identity ORM objects to API models."""

from __future__ import annotations

from nexops.modules.identity.api.schemas import CurrentUserOut, DepartmentOut, RoleOut, UserOut
from nexops.modules.identity.infrastructure.models import Role, User


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        status=user.status,
        department=DepartmentOut.model_validate(user.department) if user.department else None,
        job_title=user.job_title,
        phone=user.phone,
        roles=sorted(r.key for r in user.roles),
        last_login_at=user.last_login_at,
    )


def current_user_out(user: User, permissions: frozenset[str]) -> CurrentUserOut:
    return CurrentUserOut(**user_out(user).model_dump(), permissions=sorted(permissions))


def role_out(role: Role) -> RoleOut:
    return RoleOut(
        id=role.id,
        key=role.key,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        permissions=sorted(p.code for p in role.permissions),
    )
