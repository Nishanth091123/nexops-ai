"""Effective permissions of a user = union of the permissions of all their roles."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexops.modules.identity.infrastructure.models import role_permissions, user_roles


def effective_permissions(db: Session, user_id: uuid.UUID) -> frozenset[str]:
    rows = db.scalars(
        select(role_permissions.c.permission_code)
        .join(user_roles, user_roles.c.role_id == role_permissions.c.role_id)
        .where(user_roles.c.user_id == user_id)
        .distinct()
    )
    return frozenset(rows)
