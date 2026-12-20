"""Seed a workspace: permissions, built-in roles, reference data and (optionally) demo data.

    python -m nexops.seed                      # reference data only (safe in production)
    python -m nexops.seed --demo   # + demo users and SYNTHETIC tickets (never in production)

Idempotent: running it again updates reference data and never duplicates demo rows.
Demo users use the reserved domain ``demo.example.com``; demo tickets have ``is_synthetic = true``.
The generator resolves nearly every ticket, so a share of the last few days' tickets is kept
open to give the demo a realistic working backlog.
"""

from __future__ import annotations

import argparse
import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from nexops.core.config import Environment, Settings, get_settings
from nexops.core.security import hash_password, password_problems
from nexops.db.session import get_sessionmaker
from nexops.modules.identity.domain.constants import BUILT_IN_ROLE_PERMISSIONS, BuiltInRole
from nexops.modules.identity.domain.constants import Permission as Perm
from nexops.modules.identity.infrastructure.models import (
    Department,
    Permission,
    Role,
    Tenant,
    User,
    user_roles,
)
from nexops.modules.knowledge.infrastructure.models import KbArticle, KbCategory
from nexops.modules.tickets.infrastructure.models import (
    AssignmentGroup,
    SatisfactionRating,
    SlaPolicy,
    Ticket,
    TicketCategory,
    TicketHistory,
    assignment_group_members,
)
from nexops.services.knowledge_retrieval.service import index_article_body
from nexops.synthetic.generator import (
    ASSIGNMENT_GROUPS,
    DEFAULT_SLA_MINUTES,
    DEPARTMENTS,
    TEMPLATES,
    generate_tickets,
)
from nexops.synthetic.kb_content import ARTICLES, KB_CATEGORIES, resolution_note

# example.com is reserved by IANA for documentation: these addresses can never receive mail.
DEMO_DOMAIN = "demo.example.com"
BACKLOG_DAYS = 5
BACKLOG_SHARE = 0.45

PERMISSION_DESCRIPTIONS: dict[Perm, str] = {
    Perm.TICKET_CREATE: "Create tickets",
    Perm.TICKET_READ_OWN: "View own tickets",
    Perm.TICKET_READ_ALL: "View IT staff ticket queues (own assignment groups only)",
    Perm.TICKET_READ_ALL_GROUPS: "View tickets of every department and group",
    Perm.TICKET_UPDATE: "Edit, resolve and close tickets",
    Perm.TICKET_ASSIGN: "Assign tickets to engineers and groups",
    Perm.TICKET_NOTE_INTERNAL: "Write and read internal notes",
    Perm.COPILOT_USE: "Use the AI Copilot",
    Perm.AI_OVERRIDE: "Accept or override AI suggestions",
    Perm.AI_CONFIGURE: "Configure AI providers, prompts and usage limits",
    Perm.KB_READ: "Read knowledge base articles",
    Perm.KB_WRITE: "Write and publish knowledge base articles",
    Perm.AUTOMATION_REQUEST: "Request automation runs",
    Perm.AUTOMATION_APPROVE: "Approve or reject automation runs",
    Perm.AUTOMATION_CONFIGURE: "Configure automation workflows",
    Perm.DASHBOARD_VIEW: "View the operations dashboard",
    Perm.ANALYTICS_VIEW: "View analytics and export reports",
    Perm.USER_MANAGE: "Invite, edit and disable users",
    Perm.ROLE_MANAGE: "Manage roles and permissions",
    Perm.DEPARTMENT_MANAGE: "Manage departments",
    Perm.CATEGORY_MANAGE: "Manage ticket categories",
    Perm.SLA_CONFIGURE: "Configure SLA policies",
    Perm.AUDIT_READ: "Read the audit log",
    Perm.SETTINGS_MANAGE: "Manage workspace settings and integrations",
    Perm.PARTS_APPROVE: "Approve or reject spare part / material requests",
}

ROLE_NAMES = {
    BuiltInRole.EMPLOYEE: ("Employee", "Submits requests and follows their own tickets."),
    BuiltInRole.IT_ENGINEER: ("IT Engineer", "Diagnoses, resolves and manages tickets."),
    BuiltInRole.IT_ADMIN: ("IT Manager", "Runs IT support: full access, approvals, reports."),
    BuiltInRole.OWNER: ("Owner", "Company owner or higher authority: full access."),
}

GROUP_DESCRIPTIONS = {
    "Desktop Support": "Laptops, printers and peripherals",
    "Application Support": "Email, business applications and installs",
    "Network Operations": "Wi-Fi, VPN and DNS",
    "Identity & Access": "Passwords, accounts and permissions",
    "Security Operations": "Phishing and security incidents",
    "Service Desk": "General questions and first-line triage",
}

DEMO_STAFF = [
    ("Priya Raman", "it_admin", None, "IT Operations Manager"),
    ("Arjun Mehta", "it_engineer", "Desktop Support", "Desktop Support Engineer"),
    ("Kavya Iyer", "it_engineer", "Desktop Support", "Desktop Support Engineer"),
    ("Rahul Nair", "it_engineer", "Application Support", "Application Engineer"),
    ("Sneha Kulkarni", "it_engineer", "Application Support", "Application Engineer"),
    ("Vikram Singh", "it_engineer", "Network Operations", "Network Engineer"),
    ("Meera Pillai", "it_engineer", "Identity & Access", "IAM Engineer"),
    ("Daniel Joseph", "it_engineer", "Security Operations", "Security Analyst"),
    ("Anita Das", "it_engineer", "Service Desk", "Service Desk Analyst"),
]
# Extra queues some demo engineers also work (first-line triage happens in Service Desk).
DEMO_EXTRA_GROUPS = {"Arjun Mehta": ("Service Desk",)}
DEMO_EMPLOYEES = [
    ("Karthik Subramanian", "Finance"),
    ("Lakshmi Narayanan", "HR"),
    ("Rohan Gupta", "Sales"),
    ("Divya Menon", "Marketing"),
    ("Suresh Babu", "Engineering"),
    ("Fatima Sheikh", "Operations"),
    ("Neha Sharma", "Legal"),
    ("Ajay Krishnan", "Engineering"),
    ("Pooja Reddy", "Sales"),
    ("Imran Khan", "Finance"),
]


@dataclass
class SeedResult:
    tenant_id: uuid.UUID
    created_users: int = 0
    created_tickets: int = 0
    created_articles: int = 0


def _email(name: str) -> str:
    return f"{name.lower().replace(' ', '.')}@{DEMO_DOMAIN}"


COMPANY_NAME = "Praganya Tech Solutions"
OLD_DEFAULT_TENANT_NAMES = ("NexOps Workspace", "NexaDesk Workspace")


def seed_reference(db: Session, settings: Settings) -> Tenant:
    tenant = db.scalar(select(Tenant).where(Tenant.slug == settings.default_tenant_slug))
    if tenant is None:
        tenant = Tenant(name=COMPANY_NAME, slug=settings.default_tenant_slug, is_active=True)
        db.add(tenant)
        db.flush()
    elif tenant.name in OLD_DEFAULT_TENANT_NAMES:  # rename the default workspace, keep custom ones
        tenant.name = COMPANY_NAME

    perms: dict[str, Permission] = {p.code: p for p in db.scalars(select(Permission))}
    for code, text in PERMISSION_DESCRIPTIONS.items():
        if code.value in perms:
            perms[code.value].description = text
        else:
            perms[code.value] = Permission(code=code.value, description=text)
            db.add(perms[code.value])
    db.flush()

    for key, granted in BUILT_IN_ROLE_PERMISSIONS.items():
        name, description = ROLE_NAMES[key]
        role = db.scalar(select(Role).where(Role.tenant_id == tenant.id, Role.key == key.value))
        if role is None:
            role = Role(
                tenant_id=tenant.id,
                key=key.value,
                name=name,
                description=description,
                is_system=True,
            )
            db.add(role)
        role.name, role.description, role.is_system = name, description, True
        role.permissions = sorted((perms[p.value] for p in granted), key=lambda p: p.code)

    existing_depts = set(
        db.scalars(select(Department.name).where(Department.tenant_id == tenant.id))
    )
    for name in (*DEPARTMENTS, "IT"):
        if name not in existing_depts:
            db.add(Department(tenant_id=tenant.id, name=name))

    groups = {
        g.name: g
        for g in db.scalars(select(AssignmentGroup).where(AssignmentGroup.tenant_id == tenant.id))
    }
    for name, description in GROUP_DESCRIPTIONS.items():
        if name not in groups:
            groups[name] = AssignmentGroup(tenant_id=tenant.id, name=name, description=description)
            db.add(groups[name])
    db.flush()

    cats = {
        (c.parent_id, c.name): c
        for c in db.scalars(select(TicketCategory).where(TicketCategory.tenant_id == tenant.id))
    }
    for tpl in TEMPLATES:
        top = cats.get((None, tpl.category))
        if top is None:
            top = TicketCategory(
                tenant_id=tenant.id,
                name=tpl.category,
                default_group_id=groups[ASSIGNMENT_GROUPS[tpl.category]].id,
            )
            db.add(top)
            db.flush()
            cats[(None, tpl.category)] = top
        if (top.id, tpl.subcategory) not in cats:
            sub = TicketCategory(tenant_id=tenant.id, name=tpl.subcategory, parent_id=top.id)
            db.add(sub)
            db.flush()
            cats[(top.id, tpl.subcategory)] = sub

    policies = {
        p.priority for p in db.scalars(select(SlaPolicy).where(SlaPolicy.tenant_id == tenant.id))
    }
    for priority, (response, resolution) in DEFAULT_SLA_MINUTES.items():
        if priority not in policies:
            db.add(
                SlaPolicy(
                    tenant_id=tenant.id,
                    priority=priority,
                    response_minutes=response,
                    resolution_minutes=resolution,
                )
            )
    db.flush()
    return tenant


def seed_demo_users(db: Session, tenant: Tenant, password: str) -> int:
    roles = {r.key: r for r in db.scalars(select(Role).where(Role.tenant_id == tenant.id))}
    depts = {
        d.name: d for d in db.scalars(select(Department).where(Department.tenant_id == tenant.id))
    }
    groups = {
        g.name: g
        for g in db.scalars(select(AssignmentGroup).where(AssignmentGroup.tenant_id == tenant.id))
    }
    existing = set(db.scalars(select(func.lower(User.email)).where(User.tenant_id == tenant.id)))
    pw_hash = hash_password(password)
    created = 0
    people: list[tuple[str, str, str | None, str | None, str]] = [
        (n, r, g, t, "IT") for n, r, g, t in DEMO_STAFF
    ] + [(n, "employee", None, None, d) for n, d in DEMO_EMPLOYEES]
    for name, role_key, group, title, dept in people:
        email = _email(name)
        if email in existing:
            continue
        user = User(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            email=email,
            full_name=name,
            password_hash=pw_hash,
            status="active",
            department_id=depts[dept].id,
            job_title=title,
            roles=[roles[role_key]],
        )
        db.add(user)
        db.flush()
        for g in (group, *DEMO_EXTRA_GROUPS.get(name, ())) if group else ():
            db.execute(
                insert(assignment_group_members).values(group_id=groups[g].id, user_id=user.id)
            )
        if role_key == "it_admin":  # the demo admin can also work tickets in every queue
            db.execute(
                insert(assignment_group_members),
                [{"group_id": g.id, "user_id": user.id} for g in groups.values()],
            )
        created += 1
    db.flush()
    return created


def seed_synthetic_tickets(
    db: Session, tenant: Tenant, days: int, per_day: float, seed: int
) -> int:
    if db.scalar(
        select(func.count()).where(Ticket.tenant_id == tenant.id, Ticket.is_synthetic.is_(True))
    ):
        return 0
    rng = random.Random(seed)  # noqa: S311  # nosec B311
    cats = {
        (c.parent_id, c.name): c
        for c in db.scalars(select(TicketCategory).where(TicketCategory.tenant_id == tenant.id))
    }
    groups = {
        g.name: g
        for g in db.scalars(select(AssignmentGroup).where(AssignmentGroup.tenant_id == tenant.id))
    }
    depts = {
        d.name: d for d in db.scalars(select(Department).where(Department.tenant_id == tenant.id))
    }
    members: dict[uuid.UUID, list[uuid.UUID]] = {}
    for gid, uid in db.execute(
        select(assignment_group_members.c.group_id, assignment_group_members.c.user_id)
    ).all():
        members.setdefault(gid, []).append(uid)
    employees: dict[uuid.UUID | None, list[uuid.UUID]] = {}
    all_employees: list[uuid.UUID] = []
    for uid, dept_id in db.execute(
        select(User.id, User.department_id)
        .join(user_roles, user_roles.c.user_id == User.id)
        .join(Role, Role.id == user_roles.c.role_id)
        .where(
            User.tenant_id == tenant.id,
            User.email.like(f"%@{DEMO_DOMAIN}"),
            Role.key == BuiltInRole.EMPLOYEE.value,
        )
    ).all():
        employees.setdefault(dept_id, []).append(uid)
        all_employees.append(uid)
    if not all_employees:
        raise SystemExit("Seed demo users first (--demo creates them).")

    now = datetime.now(UTC)
    rows: list[dict[str, Any]] = []
    ratings: list[tuple[int, int]] = []
    for i, s in enumerate(generate_tickets(days=days, per_day=per_day, seed=seed, end=now)):
        top = cats[(None, s.category)]
        sub = cats[(top.id, s.subcategory)]
        group = groups[s.assignment_group]
        dept = depts.get(s.requester_department)
        requester = rng.choice(employees.get(dept.id if dept else None) or all_employees)
        assignee = rng.choice(members[group.id]) if members.get(group.id) else None
        resolved_at = s.resolved_at
        if (
            resolved_at is not None
            and now - s.created_at < timedelta(days=BACKLOG_DAYS)
            and rng.random() < BACKLOG_SHARE
        ):
            resolved_at = None  # keep as open backlog
        breached = (resolved_at or now) > s.resolution_due_at
        if resolved_at is not None:
            status = "closed" if now - resolved_at > timedelta(days=3) else "resolved"
        else:
            status = rng.choices(
                ["new", "triaged", "in_progress", "waiting_on_user"], weights=[2, 2, 5, 1]
            )[0]
            if status == "new":
                assignee = None
        rows.append(
            {
                "id": uuid.uuid4(),
                "tenant_id": tenant.id,
                "title": s.title,
                "description": s.description,
                "status": status,
                "priority": s.priority,
                "severity": s.severity,
                "source": "portal",
                "requester_id": requester,
                "assignee_id": assignee,
                "assignment_group_id": group.id,
                "category_id": top.id,
                "subcategory_id": sub.id,
                "department_id": dept.id if dept else None,
                "urgency_score": s.urgency_score,
                "category_set_by": "human",
                "priority_set_by": "human",
                "response_due_at": s.response_due_at,
                "resolution_due_at": s.resolution_due_at,
                "first_response_at": s.first_response_at
                if s.first_response_at <= now and status != "new"
                else None,
                "resolved_at": resolved_at,
                "closed_at": resolved_at + timedelta(days=3)
                if resolved_at and status == "closed"
                else None,
                "sla_paused_seconds": 0,
                "sla_paused_since": now if status == "waiting_on_user" else None,
                "sla_breached": breached and resolved_at is not None,
                "resolution_notes": resolution_note(s.subcategory, i) if resolved_at else None,
                "escalation_level": 0,
                "is_synthetic": True,
                "created_at": s.created_at,
                "updated_at": resolved_at or s.created_at,
            }
        )
        if s.satisfaction is not None and resolved_at is not None:
            ratings.append((i, s.satisfaction))
    for start in range(0, len(rows), 1000):
        db.execute(insert(Ticket), rows[start : start + 1000])
    history: list[dict[str, Any]] = []
    for r in rows:
        history.append(
            {
                "id": uuid.uuid4(),
                "tenant_id": tenant.id,
                "ticket_id": r["id"],
                "actor_id": r["requester_id"],
                "actor_type": "user",
                "event": "created",
                "created_at": r["created_at"],
            }
        )
        if r["resolved_at"]:
            history.append(
                {
                    "id": uuid.uuid4(),
                    "tenant_id": tenant.id,
                    "ticket_id": r["id"],
                    "actor_id": r["assignee_id"],
                    "actor_type": "user",
                    "event": "status_changed",
                    "field": "status",
                    "old_value": "in_progress",
                    "new_value": "resolved",
                    "created_at": r["resolved_at"],
                }
            )
    for start in range(0, len(history), 2000):
        db.execute(insert(TicketHistory), history[start : start + 2000])
    rating_rows = [
        {
            "id": uuid.uuid4(),
            "tenant_id": tenant.id,
            "ticket_id": rows[i]["id"],
            "rated_by_id": rows[i]["requester_id"],
            "score": score,
            "created_at": rows[i]["resolved_at"] + timedelta(hours=2),
            "updated_at": rows[i]["resolved_at"] + timedelta(hours=2),
        }
        for i, score in ratings
    ]
    for start in range(0, len(rating_rows), 2000):
        db.execute(insert(SatisfactionRating), rating_rows[start : start + 2000])
    return len(rows)


def seed_kb(db: Session, tenant: Tenant) -> int:
    """Create KB categories and the SYNTHETIC demo articles (idempotent by title)."""
    cats = {
        c.name: c for c in db.scalars(select(KbCategory).where(KbCategory.tenant_id == tenant.id))
    }
    for name in KB_CATEGORIES:
        if name not in cats:
            cats[name] = KbCategory(tenant_id=tenant.id, name=name)
            db.add(cats[name])
    db.flush()
    existing = set(
        db.scalars(select(KbArticle.title).where(KbArticle.tenant_id == tenant.id)).all()
    )
    author = db.scalar(
        select(User.id).where(
            User.tenant_id == tenant.id, User.email == f"priya.raman@{DEMO_DOMAIN}"
        )
    )
    created = 0
    for category, title, visibility, body in ARTICLES:
        if title in existing:
            continue
        article = KbArticle(
            tenant_id=tenant.id,
            title=title,
            category_id=cats[category].id,
            body=body,
            status="published",
            author_id=author,
            visibility=visibility,
            is_synthetic=True,
        )
        db.add(article)
        db.flush()
        index_article_body(db, article)
        created += 1
    return created


def run(
    *,
    demo: bool,
    password: str | None,
    days: int,
    per_day: float,
    seed: int,
    settings: Settings | None = None,
) -> SeedResult:
    settings = settings or get_settings()
    with get_sessionmaker()() as db:
        tenant = seed_reference(db, settings)
        result = SeedResult(tenant_id=tenant.id)
        if demo:
            if settings.environment == Environment.PRODUCTION and not settings.allow_demo_data:
                raise SystemExit(
                    "Refusing to create demo users and synthetic tickets in production "
                    "(set ALLOW_DEMO_DATA=true for a labelled portfolio demo)."
                )
            if not password:
                raise SystemExit(
                    "Set SEED_DEMO_PASSWORD or pass --demo-password for the demo accounts."
                )
            if problems := password_problems(password):
                raise SystemExit("Demo password rejected: " + " ".join(problems))
            result.created_users = seed_demo_users(db, tenant, password)
            result.created_tickets = seed_synthetic_tickets(db, tenant, days, per_day, seed)
            result.created_articles = seed_kb(db, tenant)
        # Automation catalogue rows and the labelled simulated environment (idempotent).
        from nexops.services.workflow_automation.service import sync_workflows

        sync_workflows(db, tenant.id)
        db.commit()
    return result


def main() -> None:  # pragma: no cover - CLI wrapper
    parser = argparse.ArgumentParser(
        description="Seed NexOps AI reference data and optional SYNTHETIC demo data"
    )
    parser.add_argument(
        "--demo", action="store_true", help="also create demo users and synthetic tickets"
    )
    configured = get_settings().seed_demo_password
    parser.add_argument(
        "--demo-password",
        default=configured.get_secret_value() if configured else None,
        help="defaults to SEED_DEMO_PASSWORD from the environment or .env",
    )
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--per-day", type=float, default=30.0)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    result = run(
        demo=args.demo,
        password=args.demo_password,
        days=args.days,
        per_day=args.per_day,
        seed=args.seed,
    )
    print(f"Reference data ready (tenant {result.tenant_id}).")
    if args.demo:
        print(
            f"Demo users created: {result.created_users}; "
            f"SYNTHETIC tickets created: {result.created_tickets}; "
            f"SYNTHETIC KB articles created: {result.created_articles}."
        )
        print(
            f"Demo sign-in: priya.raman@{DEMO_DOMAIN} (admin), "
            f"arjun.mehta@{DEMO_DOMAIN} (engineer), "
            f"karthik.subramanian@{DEMO_DOMAIN} (employee)."
        )


if __name__ == "__main__":  # pragma: no cover
    main()
