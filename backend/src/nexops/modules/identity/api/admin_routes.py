"""/users, /roles, /permissions and /departments endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, status

from nexops.api.deps import AppSettings, CurrentPrincipal, DbSession, Principal, require
from nexops.core import idempotency
from nexops.modules.identity.api.schemas import (
    DepartmentInput,
    DepartmentOut,
    InviteRequest,
    PermissionOut,
    RoleInput,
    RoleOut,
    UserOut,
    UserPage,
    UserStatus,
    UserUpdate,
)
from nexops.modules.identity.application import admin_service
from nexops.modules.identity.application.serializers import role_out, user_out

router = APIRouter()

UserManager = Annotated[Principal, Depends(require("user.manage"))]
RoleManager = Annotated[Principal, Depends(require("role.manage"))]
DeptManager = Annotated[Principal, Depends(require("department.manage"))]


@router.get("/users", operation_id="listUsers", tags=["Users"])
def list_users(
    principal: UserManager,
    db: DbSession,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    q: Annotated[str | None, Query(max_length=100)] = None,
    role: str | None = None,
    status: UserStatus | None = None,
) -> UserPage:
    users, next_cursor = admin_service.list_users(
        db, principal.tenant_id, q=q, role=role, status=status, cursor=cursor, limit=limit
    )
    return UserPage(items=[user_out(u) for u in users], next_cursor=next_cursor)


@router.post(
    "/users/invitations",
    operation_id="inviteUser",
    tags=["Users"],
    status_code=status.HTTP_201_CREATED,
)
def invite_user(
    body: InviteRequest,
    principal: UserManager,
    db: DbSession,
    settings: AppSettings,
    idempotency_key: Annotated[str | None, Header(max_length=64)] = None,
) -> UserOut:
    existing = idempotency.lookup("invite", principal.id, idempotency_key)
    if existing:
        return user_out(admin_service.get_user(db, principal.tenant_id, existing))
    user = admin_service.invite_user(db, settings, principal.user, body)
    idempotency.remember("invite", principal.id, idempotency_key, user.id)
    return user_out(user)


@router.post(
    "/users/{user_id}/invitations",
    operation_id="resendInvitation",
    tags=["Users"],
    status_code=status.HTTP_201_CREATED,
)
def resend_invitation(
    user_id: uuid.UUID, principal: UserManager, db: DbSession, settings: AppSettings
) -> UserOut:
    """Email a new invitation link to a user who has not accepted yet; old links stop working."""
    return user_out(admin_service.resend_invitation(db, settings, principal.user, user_id))


@router.get("/users/{user_id}", operation_id="getUser", tags=["Users"])
def get_user(user_id: uuid.UUID, principal: UserManager, db: DbSession) -> UserOut:
    return user_out(admin_service.get_user(db, principal.tenant_id, user_id))


@router.patch("/users/{user_id}", operation_id="updateUser", tags=["Users"])
def update_user(
    user_id: uuid.UUID, body: UserUpdate, principal: UserManager, db: DbSession
) -> UserOut:
    return user_out(
        admin_service.update_user(db, principal.user, principal.permissions, user_id, body)
    )


@router.get("/roles", operation_id="listRoles", tags=["Users"])
def list_roles(principal: RoleManager, db: DbSession) -> list[RoleOut]:
    return [role_out(r) for r in admin_service.list_roles(db, principal.tenant_id)]


@router.post(
    "/roles", operation_id="createRole", tags=["Users"], status_code=status.HTTP_201_CREATED
)
def create_role(body: RoleInput, principal: RoleManager, db: DbSession) -> RoleOut:
    return role_out(admin_service.create_role(db, principal.user, body))


@router.put("/roles/{role_id}", operation_id="updateRole", tags=["Users"])
def update_role(
    role_id: uuid.UUID, body: RoleInput, principal: RoleManager, db: DbSession
) -> RoleOut:
    return role_out(admin_service.update_role(db, principal.user, role_id, body))


@router.get("/permissions", operation_id="listPermissions", tags=["Users"])
def list_permissions(principal: RoleManager, db: DbSession) -> list[PermissionOut]:
    return [
        PermissionOut(code=p.code, description=p.description)
        for p in admin_service.list_permissions(db)
    ]


@router.get("/departments", operation_id="listDepartments", tags=["Users"])
def list_departments(principal: CurrentPrincipal, db: DbSession) -> list[DepartmentOut]:
    return [
        DepartmentOut.model_validate(d)
        for d in admin_service.list_departments(db, principal.tenant_id)
    ]


@router.post(
    "/departments",
    operation_id="createDepartment",
    tags=["Users"],
    status_code=status.HTTP_201_CREATED,
)
def create_department(
    body: DepartmentInput, principal: DeptManager, db: DbSession
) -> DepartmentOut:
    return DepartmentOut.model_validate(admin_service.create_department(db, principal.user, body))
