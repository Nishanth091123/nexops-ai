"""Identity domain constants: built-in roles and the permission catalogue.

Permissions are the unit of authorization. Roles are bundles of permissions, so an
administrator can create custom roles (for example "IT Manager") without code changes.
"""

from __future__ import annotations

from enum import StrEnum


class BuiltInRole(StrEnum):
    EMPLOYEE = "employee"
    IT_ENGINEER = "it_engineer"
    IT_ADMIN = "it_admin"  # shown as "IT Manager": full access
    OWNER = "owner"  # company owner / higher authority: full access


class Permission(StrEnum):
    # Tickets
    TICKET_CREATE = "ticket.create"
    TICKET_READ_OWN = "ticket.read.own"
    TICKET_READ_ALL = "ticket.read.all"  # staff view; limited to own groups without the next one
    TICKET_READ_ALL_GROUPS = "ticket.read.all_groups"
    TICKET_UPDATE = "ticket.update"
    TICKET_ASSIGN = "ticket.assign"
    TICKET_NOTE_INTERNAL = "ticket.note.internal"
    # AI
    COPILOT_USE = "copilot.use"
    AI_OVERRIDE = "ai.override"
    AI_CONFIGURE = "ai.configure"
    # Knowledge base
    KB_READ = "kb.read"
    KB_WRITE = "kb.write"
    # Automation
    AUTOMATION_REQUEST = "automation.request"
    AUTOMATION_APPROVE = "automation.approve"
    AUTOMATION_CONFIGURE = "automation.configure"
    # Analytics
    DASHBOARD_VIEW = "dashboard.view"
    ANALYTICS_VIEW = "analytics.view"
    # Administration
    USER_MANAGE = "user.manage"
    ROLE_MANAGE = "role.manage"
    DEPARTMENT_MANAGE = "department.manage"
    CATEGORY_MANAGE = "category.manage"
    SLA_CONFIGURE = "sla.configure"
    AUDIT_READ = "audit.read"
    SETTINGS_MANAGE = "settings.manage"
    # Spare parts / material requests raised from tickets
    PARTS_APPROVE = "parts.approve"


_EMPLOYEE: frozenset[Permission] = frozenset(
    {
        Permission.TICKET_CREATE,
        Permission.TICKET_READ_OWN,
        Permission.COPILOT_USE,
        Permission.KB_READ,
    }
)

_ENGINEER: frozenset[Permission] = _EMPLOYEE | {
    Permission.TICKET_READ_ALL,
    Permission.TICKET_UPDATE,
    Permission.TICKET_ASSIGN,
    Permission.TICKET_NOTE_INTERNAL,
    Permission.AI_OVERRIDE,
    Permission.KB_WRITE,
    Permission.AUTOMATION_REQUEST,
}

BUILT_IN_ROLE_PERMISSIONS: dict[BuiltInRole, frozenset[Permission]] = {
    BuiltInRole.EMPLOYEE: _EMPLOYEE,
    BuiltInRole.IT_ENGINEER: _ENGINEER,
    BuiltInRole.IT_ADMIN: frozenset(Permission),
    BuiltInRole.OWNER: frozenset(Permission),
}

USER_STATUSES = ("invited", "active", "disabled")
