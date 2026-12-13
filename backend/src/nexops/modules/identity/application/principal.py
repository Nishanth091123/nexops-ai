"""The authenticated caller, as seen by application services."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from nexops.modules.identity.infrastructure.models import User


@dataclass(frozen=True)
class Principal:
    user: User
    session_id: uuid.UUID
    permissions: frozenset[str]

    @property
    def id(self) -> uuid.UUID:
        return self.user.id

    @property
    def tenant_id(self) -> uuid.UUID:
        return self.user.tenant_id

    def can(self, *permissions: str) -> bool:
        return any(p in self.permissions for p in permissions)
