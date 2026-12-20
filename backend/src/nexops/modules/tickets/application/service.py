"""Ticket lifecycle use cases.

Every change: validates permissions and state, writes ``ticket_history`` (what changed) and
``audit_logs`` (who did what, from where), notifies the people involved, and pushes a
live event so queues and dashboards refresh. All in one transaction.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, BinaryIO

import structlog
from sqlalchemy import ColumnElement, Select, and_, false, func, literal, or_, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from nexops.ai_platform.models import AiSuggestion
from nexops.core.config import Settings, get_settings
from nexops.core.errors import AppError, Conflict, Forbidden, NotFound, ValidationFailed
from nexops.core.pagination import decode_cursor, encode_cursor
from nexops.core.storage import LocalStorage
from nexops.modules.audit.application import service as audit
from nexops.modules.identity.application.principal import Principal
from nexops.modules.identity.infrastructure.models import User, role_permissions, user_roles
from nexops.modules.notifications.application.service import notify, ticket_changed
from nexops.modules.tickets.api.schemas import AssignRequest, TicketCreate, TicketUpdate
from nexops.modules.tickets.domain.constants import (
    OPEN_STATUSES,
    Priority,
    TicketStatus,
    can_transition,
)
from nexops.modules.tickets.domain.sla import (
    AT_RISK_FRACTION,
    due_times,
    format_number,
    parse_number,
)
from nexops.modules.tickets.infrastructure.models import (
    AssignmentGroup,
    SatisfactionRating,
    SlaPolicy,
    Ticket,
    TicketAttachment,
    TicketCategory,
    TicketComment,
    TicketHistory,
    TicketLink,
    assignment_group_members,
)

READ_ALL = "ticket.read.all"
READ_OWN = "ticket.read.own"
READ_ALL_GROUPS = "ticket.read.all_groups"
log = structlog.get_logger(__name__)
UPDATE = "ticket.update"
INTERNAL = "ticket.note.internal"
_OPEN = tuple(s.value for s in OPEN_STATUSES)
_FAR_FUTURE = datetime(9999, 1, 1, tzinfo=UTC)
# Statuses with dedicated endpoints (they need a reason or notes).
_ENDPOINT_ONLY = {TicketStatus.RESOLVED: "resolve", TicketStatus.ESCALATED: "escalate"}


def _now() -> datetime:
    return datetime.now(UTC)


def _link(t: Ticket) -> str:
    return f"/tickets/{t.id}"


# ----------------------------------------------------------------------------- helpers
def _history(
    db: Session,
    t: Ticket,
    actor: uuid.UUID | None,
    event: str,
    field: str | None = None,
    old: Any = None,
    new: Any = None,
    actor_type: str = "user",
) -> None:
    db.add(
        TicketHistory(
            tenant_id=t.tenant_id,
            ticket_id=t.id,
            actor_id=actor,
            actor_type=actor_type,
            event=event,
            field=field,
            old_value=None if old is None else str(old),
            new_value=None if new is None else str(new),
            created_at=_now(),
        )
    )


# Public name for other modules (AI suggestions write to the same ticket timeline).
record_history = _history


def _policy(db: Session, tenant_id: uuid.UUID, priority: str) -> SlaPolicy | None:
    return db.scalar(
        select(SlaPolicy).where(SlaPolicy.tenant_id == tenant_id, SlaPolicy.priority == priority)
    )


def _apply_sla(db: Session, t: Ticket) -> None:
    policy = _policy(db, t.tenant_id, t.priority)
    if policy is None:
        t.response_due_at = t.resolution_due_at = None
        return
    t.response_due_at, t.resolution_due_at = due_times(
        t.created_at, policy.response_minutes, policy.resolution_minutes, t.sla_paused_seconds
    )


def _pause_or_resume(t: Ticket, new_status: str, now: datetime) -> None:
    if new_status == TicketStatus.WAITING_ON_USER and t.sla_paused_since is None:
        t.sla_paused_since = now
    elif new_status != TicketStatus.WAITING_ON_USER and t.sla_paused_since is not None:
        paused = int((now - t.sla_paused_since).total_seconds())
        t.sla_paused_seconds += paused
        shift = timedelta(seconds=paused)
        if t.resolution_due_at:
            t.resolution_due_at += shift
        if t.response_due_at and t.first_response_at is None:
            t.response_due_at += shift
        t.sla_paused_since = None


def _set_status(
    db: Session, t: Ticket, target: TicketStatus, actor: uuid.UUID | None, actor_type: str = "user"
) -> None:
    current = TicketStatus(t.status)
    if current == target:
        return
    if not can_transition(current, target):
        raise Conflict(
            f"A ticket cannot move from {current.value} to {target.value}.",
            code="invalid_transition",
        )
    now = _now()
    _pause_or_resume(t, target, now)
    if (
        target in (TicketStatus.IN_PROGRESS, TicketStatus.WAITING_ON_USER, TicketStatus.RESOLVED)
        and t.first_response_at is None
    ):
        t.first_response_at = now
    if target == TicketStatus.RESOLVED:
        t.resolved_at = now
        t.sla_breached = t.resolution_due_at is not None and now > t.resolution_due_at
    if target == TicketStatus.CLOSED:
        t.closed_at = now
        if t.resolved_at is None:
            t.sla_breached = t.resolution_due_at is not None and now > t.resolution_due_at
    t.status = target.value
    _history(db, t, actor, "status_changed", "status", current.value, target.value, actor_type)


def _is_staff(p: Principal) -> bool:
    return p.can(UPDATE)


def scope_filter(p: Principal) -> ColumnElement[bool]:
    """Which tickets a person may see.

    Managers and owners (``ticket.read.all_groups``) see every ticket. IT engineers
    (``ticket.read.all`` only) see the tickets of their own assignment groups, tickets assigned
    to them and their own requests, nothing from other departments. Everyone else sees only the
    tickets they raised.
    """
    if p.can(READ_ALL) and p.can(READ_ALL_GROUPS):
        return true()
    if p.can(READ_ALL):
        return or_(
            Ticket.assignment_group_id.in_(_my_group_ids(p)),
            Ticket.assignee_id == p.id,
            Ticket.requester_id == p.id,
        )
    if p.can(READ_OWN):
        return Ticket.requester_id == p.id
    return false()


def sees_all_groups(p: Principal) -> bool:
    return p.can(READ_ALL) and p.can(READ_ALL_GROUPS)


def can_see(db: Session, p: Principal, t: Ticket) -> bool:
    try:
        visible_ticket(db, p, t.id)
    except NotFound:
        return False
    return True


def visible_ticket(db: Session, p: Principal, ticket_id: uuid.UUID) -> Ticket:
    t = db.get(Ticket, ticket_id)
    if t is None or t.tenant_id != p.tenant_id:
        raise NotFound("Ticket not found.")
    if sees_all_groups(p) or (p.can(READ_OWN) and t.requester_id == p.id):
        return t
    if p.can(READ_ALL) and (
        t.assignee_id == p.id
        or t.requester_id == p.id
        or (
            t.assignment_group_id is not None
            and p.id in _group_member_ids(db, t.assignment_group_id)
        )
    ):
        return t
    raise NotFound("Ticket not found.")  # 404, not 403: do not reveal that it exists


def _staff_ticket(db: Session, p: Principal, ticket_id: uuid.UUID) -> Ticket:
    if not _is_staff(p):
        raise Forbidden("Only IT staff can do this.")
    return visible_ticket(db, p, ticket_id)


def _group_member_ids(db: Session, group_id: uuid.UUID | None) -> list[uuid.UUID]:
    if group_id is None:
        return []
    return list(
        db.scalars(
            select(assignment_group_members.c.user_id).where(
                assignment_group_members.c.group_id == group_id
            )
        )
    )


def _users_with_permission(db: Session, tenant_id: uuid.UUID, code: str) -> list[uuid.UUID]:
    return list(
        db.scalars(
            select(User.id)
            .join(user_roles, user_roles.c.user_id == User.id)
            .join(role_permissions, role_permissions.c.role_id == user_roles.c.role_id)
            .where(
                User.tenant_id == tenant_id,
                User.status == "active",
                role_permissions.c.permission_code == code,
            )
            .distinct()
        )
    )


users_with_permission = _users_with_permission  # used by the admin group endpoints


def _category(
    db: Session,
    tenant_id: uuid.UUID,
    category_id: uuid.UUID | None,
    *,
    parent: uuid.UUID | None = None,
    field: str = "category_id",
) -> TicketCategory | None:
    if category_id is None:
        return None
    c = db.get(TicketCategory, category_id)
    if c is None or c.tenant_id != tenant_id or not c.is_active:
        raise ValidationFailed(
            "Unknown category.", details=[{"field": field, "issue": "not found or inactive"}]
        )
    if field == "category_id" and c.parent_id is not None:
        raise ValidationFailed(
            "Choose a top-level category.", details=[{"field": field, "issue": "is a subcategory"}]
        )
    if field == "subcategory_id" and c.parent_id != parent:
        raise ValidationFailed(
            "The subcategory does not belong to the category.",
            details=[{"field": field, "issue": "does not belong to category_id"}],
        )
    return c


def _snapshot(t: Ticket) -> dict[str, Any]:
    return {
        k: (str(v) if isinstance(v, uuid.UUID | datetime) else v)
        for k, v in {
            "status": t.status,
            "priority": t.priority,
            "severity": t.severity,
            "title": t.title,
            "category_id": t.category_id,
            "subcategory_id": t.subcategory_id,
            "assignee_id": t.assignee_id,
            "assignment_group_id": t.assignment_group_id,
            "escalation_level": t.escalation_level,
        }.items()
    }


def _audit(
    db: Session,
    p: Principal,
    t: Ticket,
    action: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    audit.record(
        db,
        tenant_id=t.tenant_id,
        actor_id=p.id,
        action=action,
        entity_type="ticket",
        entity_id=t.id,
        before=before,
        after=after,
    )


# ----------------------------------------------------------------------------- create / read
def take_over(db: Session, t: Ticket, p: Principal, *, always: bool = False) -> None:
    """Make the person actually working the ticket its assignee.

    Auto-assign picks someone up front, but a colleague in the same group often does the work.
    When an engineer replies, changes the status, sets a date, orders a part or writes the report,
    the ticket moves to them (managers supervising do not take tickets over by commenting).
    Resolving always records the resolver as the assignee (``always=True``), so the ticket, the
    employee's view and the management reports name the person who fixed it.
    """
    if t.assignee_id == p.id or not p.can("ticket.update"):
        return
    if not always and p.can(READ_ALL_GROUPS):
        return
    previous = t.assignee_id
    t.assignee_id = p.id
    _history(db, t, p.id, "assigned", "assignee", previous, p.id)
    if previous is not None:
        notify(
            db,
            tenant_id=t.tenant_id,
            user_ids=[previous],
            kind="ticket_assigned",
            title=f"{format_number(t.number)} was taken over by {p.user.full_name}",
            body=t.title,
            link=_link(t),
            exclude=p.id,
        )


def _auto_assignee(db: Session, t: Ticket) -> uuid.UUID | None:
    """Route category -> group -> the group's engineer with the fewest open tickets.

    Managers (who see every group) are left out: they are members of groups to help, not to
    receive the queue. Ties go to the same person every time (stable order by id).
    """
    if t.assignment_group_id is None:
        return None
    engineers = set(_users_with_permission(db, t.tenant_id, UPDATE)) - set(
        _users_with_permission(db, t.tenant_id, READ_ALL_GROUPS)
    )
    candidates = [u for u in _group_member_ids(db, t.assignment_group_id) if u in engineers]
    if not candidates:
        return None
    load = dict(
        db.execute(
            select(Ticket.assignee_id, func.count())
            .where(Ticket.assignee_id.in_(candidates), Ticket.status.in_(_OPEN))
            .group_by(Ticket.assignee_id)
        ).all()
    )
    return min(candidates, key=lambda u: (load.get(u, 0), str(u)))


def create_ticket(db: Session, p: Principal, body: TicketCreate) -> Ticket:
    if body.priority == Priority.P1 and not _is_staff(p):
        raise ValidationFailed(
            "Employees cannot set P1 directly. "
            "Describe the business impact and IT will prioritise it.",
            details=[{"field": "priority", "issue": "P1 requires IT staff"}],
        )
    category = _category(db, p.tenant_id, body.category_id)
    if body.subcategory_id and category is None:
        raise ValidationFailed(
            "Choose a category first.",
            details=[{"field": "subcategory_id", "issue": "needs category_id"}],
        )
    sub = _category(
        db,
        p.tenant_id,
        body.subcategory_id,
        parent=category.id if category else None,
        field="subcategory_id",
    )
    now = _now()
    t = Ticket(
        id=uuid.uuid4(),
        tenant_id=p.tenant_id,
        title=body.title.strip(),
        description=body.description.strip(),
        status=TicketStatus.NEW.value,
        priority=(body.priority or Priority.P3).value,
        severity="medium",
        source=body.source,
        requester_id=p.id,
        department_id=p.user.department_id,
        category_id=category.id if category else None,
        subcategory_id=sub.id if sub else None,
        assignment_group_id=(category.default_group_id if category else None)
        or _triage_group_id(db, p.tenant_id),
        category_set_by="human" if category else None,
        priority_set_by="human" if body.priority else None,
        created_at=now,
        updated_at=now,
        sla_paused_seconds=0,
        escalation_level=0,
    )
    routed = _auto_route(db, t) if category is None else None
    _apply_sla(db, t)
    db.add(t)
    db.flush()
    _history(db, t, p.id, "created", None, None, format_number(t.number))
    if routed:
        _history(db, t, None, "auto_routed", "category", None, routed, actor_type="ai")
    auto = _auto_assignee(db, t) if get_settings().auto_assign else None
    if auto is not None:
        t.assignee_id = auto
        _history(db, t, None, "assigned", "assignee", None, auto, actor_type="system")
        notify(
            db,
            tenant_id=t.tenant_id,
            user_ids=[auto],
            kind="ticket_assigned",
            title=f"{format_number(t.number)} assigned to you",
            body=t.title,
            link=_link(t),
            exclude=p.id,
        )
    _audit(db, p, t, "ticket.created", after=_snapshot(t))
    notify(
        db,
        tenant_id=t.tenant_id,
        user_ids=_group_member_ids(db, t.assignment_group_id),
        kind="ticket_queued",
        title=f"New ticket {format_number(t.number)} in your queue",
        body=t.title,
        link=_link(t),
        exclude=p.id,
    )
    ticket_changed(db, t.tenant_id, t.id, "created")
    db.commit()
    return t


TRIAGE_GROUP = "Service Desk"


def _auto_route(db: Session, t: Ticket) -> str | None:
    """Pick category, subcategory and team from the ticket text when the employee chose none.

    Uses the trained text classifier only (local, fast, no API key). Below the confidence
    threshold, or without a trained model, the ticket stays uncategorised and goes to the
    Service Desk for a person to triage. The choice is recorded as set by AI, shown on the
    ticket, and IT can change it like any other field.
    """
    settings = get_settings()
    if not settings.auto_route:
        return None
    from nexops.ml.predict import classify_text

    try:
        ml = classify_text(db, t.title, t.description)
    except Exception:  # a broken model must never stop a ticket from being raised
        log.warning("auto_route_failed", exc_info=True)
        return None
    threshold = settings.auto_route_min_confidence
    cat_conf = float(ml.get("category_confidence", ml["confidence"])) if ml else 0.0
    if not ml or cat_conf < threshold:
        return None
    rows = list(
        db.scalars(
            select(TicketCategory).where(
                TicketCategory.tenant_id == t.tenant_id, TicketCategory.is_active.is_(True)
            )
        )
    )
    cat = next(
        (c for c in rows if c.parent_id is None and c.name.lower() == str(ml["category"]).lower()),
        None,
    )
    if cat is None:
        return None
    sub = next(
        (
            c
            for c in rows
            if c.parent_id == cat.id and c.name.lower() == str(ml["subcategory"]).lower()
        ),
        None,
    )
    if float(ml["confidence"]) < threshold:  # sure of the area, not of the exact issue
        sub = None
    group = (sub.default_group_id if sub else None) or cat.default_group_id
    t.category_id, t.subcategory_id, t.category_set_by = cat.id, sub.id if sub else None, "auto"
    if group:
        t.assignment_group_id = group
    pct = round(cat_conf * 100)
    return f"{cat.name}{' / ' + sub.name if sub else ''} ({pct}%, {ml['model']})"


def _triage_group_id(db: Session, tenant_id: uuid.UUID) -> uuid.UUID | None:
    """Uncategorised tickets go to the first-line Service Desk group, so some team owns them."""
    return db.scalar(
        select(AssignmentGroup.id).where(
            AssignmentGroup.tenant_id == tenant_id, AssignmentGroup.name == TRIAGE_GROUP
        )
    )


def _sort_spec(sort: str) -> list[tuple[Any, bool]]:
    """(expression, descending) pairs; id is always the final tie-breaker."""
    due = func.coalesce(Ticket.resolution_due_at, literal(_FAR_FUTURE))
    specs: dict[str, list[tuple[Any, bool]]] = {
        "-created_at": [(Ticket.created_at, True)],
        "created_at": [(Ticket.created_at, False)],
        "priority": [(Ticket.priority, False), (Ticket.created_at, True)],
        "resolution_due_at": [(due, False)],
    }
    return [*specs[sort], (Ticket.id, True)]


def _after(spec: list[tuple[Any, bool]], values: list[Any]) -> ColumnElement[bool]:
    clauses = []
    for i, (expr, desc) in enumerate(spec):
        eq = [spec[j][0] == values[j] for j in range(i)]
        clauses.append(and_(*eq, expr < values[i] if desc else expr > values[i]))
    return or_(*clauses)


def _cursor_values(t: Ticket, sort: str) -> list[Any]:
    due = t.resolution_due_at or _FAR_FUTURE
    by: dict[str, list[Any]] = {
        "-created_at": [t.created_at],
        "created_at": [t.created_at],
        "priority": [t.priority, t.created_at],
        "resolution_due_at": [due],
    }
    return [*by[sort], t.id]


def _decode_values(raw: list[Any], sort: str) -> list[Any]:
    try:
        if sort == "priority":
            return [str(raw[0]), datetime.fromisoformat(raw[1]), uuid.UUID(raw[2])]
        return [datetime.fromisoformat(raw[0]), uuid.UUID(raw[1])]
    except (ValueError, TypeError, IndexError) as exc:
        raise AppError("The page cursor is not valid.", code="invalid_cursor") from exc


def sla_filter(kind: str, now: datetime) -> ColumnElement[bool]:
    """SQL version of ``domain.sla.sla_state`` (kept in step by tests)."""
    running = and_(Ticket.status.in_(_OPEN), Ticket.sla_paused_since.is_(None))
    window = func.extract("epoch", Ticket.resolution_due_at - Ticket.created_at)
    remaining = func.extract("epoch", Ticket.resolution_due_at - literal(now))
    if kind == "breached":
        return or_(
            and_(running, Ticket.resolution_due_at < now),
            and_(Ticket.status.not_in(_OPEN), Ticket.sla_breached.is_(True)),
        )
    at_risk = and_(running, Ticket.resolution_due_at >= now, remaining <= window * AT_RISK_FRACTION)
    if kind == "at_risk":
        return at_risk
    return and_(
        running,
        or_(
            Ticket.resolution_due_at.is_(None),
            and_(Ticket.resolution_due_at >= now, remaining > window * AT_RISK_FRACTION),
        ),
    )


def _my_group_ids(p: Principal) -> Select[tuple[uuid.UUID]]:
    return select(assignment_group_members.c.group_id).where(
        assignment_group_members.c.user_id == p.id
    )


def queue_counts(db: Session, p: Principal) -> dict[str, int]:
    """Open-ticket counts for the agent workspace queues (IT staff only)."""
    if not p.can(READ_ALL):
        raise Forbidden("You do not have permission to view ticket queues.")
    now = _now()
    open_ = and_(Ticket.tenant_id == p.tenant_id, Ticket.status.in_(_OPEN), scope_filter(p))
    row = db.execute(
        select(
            func.count().filter(Ticket.assignee_id == p.id),
            func.count().filter(Ticket.assignment_group_id.in_(_my_group_ids(p))),
            func.count().filter(Ticket.assignee_id.is_(None)),
            func.count().filter(sla_filter("at_risk", now)),
            func.count().filter(sla_filter("breached", now)),
            func.count(),
        ).where(open_)
    ).one()
    keys = ("mine", "my_groups", "unassigned", "at_risk", "breached", "open")
    return {k: int(v or 0) for k, v in zip(keys, row, strict=True)}


def list_tickets(
    db: Session,
    p: Principal,
    *,
    q: str | None,
    statuses: list[str],
    priorities: list[str],
    category_id: uuid.UUID | None,
    assignee: str | None,
    group_id: uuid.UUID | None,
    sla: str | None,
    sort: str,
    cursor: str | None,
    limit: int,
    my_groups: bool = False,
    department_id: uuid.UUID | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
) -> tuple[list[Ticket], str | None]:
    if not p.can(READ_ALL, READ_OWN):
        raise Forbidden("You do not have permission to view tickets.")
    stmt = select(Ticket).where(Ticket.tenant_id == p.tenant_id, scope_filter(p))
    if q:
        number = parse_number(q)
        like = f"%{q.strip()}%"
        cond = or_(Ticket.title.ilike(like), Ticket.description.ilike(like))
        stmt = stmt.where(or_(cond, Ticket.number == number) if number is not None else cond)
    if statuses:
        stmt = stmt.where(Ticket.status.in_(statuses))
    if priorities:
        stmt = stmt.where(Ticket.priority.in_(priorities))
    if category_id:
        stmt = stmt.where(
            or_(Ticket.category_id == category_id, Ticket.subcategory_id == category_id)
        )
    if assignee:
        if assignee == "me":
            stmt = stmt.where(Ticket.assignee_id == p.id)
        elif assignee == "none":
            stmt = stmt.where(Ticket.assignee_id.is_(None))
        else:
            try:
                stmt = stmt.where(Ticket.assignee_id == uuid.UUID(assignee))
            except ValueError as exc:
                raise ValidationFailed(
                    "assignee_id must be a UUID, 'me' or 'none'.",
                    details=[{"field": "assignee_id", "issue": "invalid"}],
                ) from exc
    if group_id:
        stmt = stmt.where(Ticket.assignment_group_id == group_id)
    if my_groups:
        stmt = stmt.where(Ticket.assignment_group_id.in_(_my_group_ids(p)))
    if department_id:
        stmt = stmt.where(Ticket.department_id == department_id)
    if created_from:
        stmt = stmt.where(Ticket.created_at >= created_from)
    if created_to:
        stmt = stmt.where(Ticket.created_at < created_to)
    if sla:
        stmt = stmt.where(sla_filter(sla, _now()))
    spec = _sort_spec(sort)
    raw = decode_cursor(cursor, len(spec))
    if raw is not None:
        stmt = stmt.where(_after(spec, _decode_values(raw, sort)))
    stmt = stmt.order_by(*[(e.desc() if d else e.asc()) for e, d in spec]).limit(limit + 1)
    rows = list(db.scalars(stmt))
    next_cursor = (
        encode_cursor(_cursor_values(rows[limit - 1], sort)) if len(rows) > limit else None
    )
    return rows[:limit], next_cursor


# ----------------------------------------------------------------------------- changes
def update_ticket(db: Session, p: Principal, ticket_id: uuid.UUID, body: TicketUpdate) -> Ticket:
    t = _staff_ticket(db, p, ticket_id)
    if t.status == TicketStatus.CLOSED:
        raise Conflict("Closed tickets cannot be edited.", code="ticket_closed")
    before = _snapshot(t)
    fields = body.model_fields_set
    for name in ("title", "description"):
        value = getattr(body, name)
        if value is not None and value.strip() != getattr(t, name):
            _history(
                db,
                t,
                p.id,
                "field_changed",
                name,
                None if name == "description" else getattr(t, name),
                None if name == "description" else value.strip(),
            )
            setattr(t, name, value.strip())
    if body.severity is not None and body.severity.value != t.severity:
        _history(db, t, p.id, "field_changed", "severity", t.severity, body.severity.value)
        t.severity = body.severity.value
    if body.priority is not None and body.priority.value != t.priority:
        _history(db, t, p.id, "field_changed", "priority", t.priority, body.priority.value)
        t.priority = body.priority.value
        t.priority_set_by = "human"
        _apply_sla(db, t)
    if "category_id" in fields or "subcategory_id" in fields:
        cat_id = body.category_id if "category_id" in fields else t.category_id
        sub_id = (
            body.subcategory_id
            if "subcategory_id" in fields
            else (t.subcategory_id if cat_id == t.category_id else None)
        )
        category = _category(db, p.tenant_id, cat_id)
        sub = (
            _category(
                db,
                p.tenant_id,
                sub_id,
                parent=category.id if category else None,
                field="subcategory_id",
            )
            if sub_id
            else None
        )
        if (category.id if category else None) != t.category_id:
            _history(
                db,
                t,
                p.id,
                "field_changed",
                "category",
                t.category_id,
                category.id if category else None,
            )
        if (sub.id if sub else None) != t.subcategory_id:
            _history(
                db,
                t,
                p.id,
                "field_changed",
                "subcategory",
                t.subcategory_id,
                sub.id if sub else None,
            )
        t.category_id, t.subcategory_id = (
            (category.id if category else None),
            (sub.id if sub else None),
        )
        t.category_set_by = "human"
    if body.status is not None and body.status.value != t.status:
        if body.status in _ENDPOINT_ONLY:
            raise Conflict(
                f"Use the {_ENDPOINT_ONLY[body.status]} action for this status.", code="use_action"
            )
        _set_status(db, t, body.status, p.id)
        take_over(db, t, p)
        if body.status == TicketStatus.WAITING_ON_USER:
            notify(
                db,
                tenant_id=t.tenant_id,
                user_ids=[t.requester_id],
                kind="ticket_waiting",
                title=f"{format_number(t.number)} needs your reply",
                body=t.title,
                link=_link(t),
                exclude=p.id,
            )
    after = _snapshot(t)
    if after != before or "title" in fields or "description" in fields:
        t.updated_at = _now()
        _audit(db, p, t, "ticket.updated", before, after)
        ticket_changed(db, t.tenant_id, t.id, "updated")
    db.commit()
    return t


def assign_ticket(db: Session, p: Principal, ticket_id: uuid.UUID, body: AssignRequest) -> Ticket:
    t = visible_ticket(db, p, ticket_id)
    fields = body.model_fields_set
    if not fields:
        raise ValidationFailed("Give an assignee_id, an assignment_group_id or both.")
    if t.status == TicketStatus.CLOSED:
        raise Conflict("Closed tickets cannot be reassigned.", code="ticket_closed")
    before = _snapshot(t)
    if "assignment_group_id" in fields:
        if body.assignment_group_id is not None:
            group = db.get(AssignmentGroup, body.assignment_group_id)
            if group is None or group.tenant_id != p.tenant_id:
                raise ValidationFailed(
                    "Unknown assignment group.",
                    details=[{"field": "assignment_group_id", "issue": "not found"}],
                )
        if body.assignment_group_id != t.assignment_group_id:
            _history(
                db,
                t,
                p.id,
                "group_changed",
                "assignment_group",
                t.assignment_group_id,
                body.assignment_group_id,
            )
            t.assignment_group_id = body.assignment_group_id
    if "assignee_id" in fields:
        if body.assignee_id is not None:
            assignee = db.get(User, body.assignee_id)
            staff = set(_users_with_permission(db, p.tenant_id, UPDATE))
            if assignee is None or assignee.tenant_id != p.tenant_id or assignee.id not in staff:
                raise ValidationFailed(
                    "The assignee must be an active IT engineer.",
                    details=[{"field": "assignee_id", "issue": "not an engineer"}],
                )
            if t.assignment_group_id and assignee.id not in _group_member_ids(
                db, t.assignment_group_id
            ):
                raise ValidationFailed(
                    "The assignee is not a member of the assignment group.",
                    details=[{"field": "assignee_id", "issue": "not in group"}],
                )
        if body.assignee_id != t.assignee_id:
            _history(db, t, p.id, "assigned", "assignee", t.assignee_id, body.assignee_id)
            t.assignee_id = body.assignee_id
            if body.assignee_id is not None:
                notify(
                    db,
                    tenant_id=t.tenant_id,
                    user_ids=[body.assignee_id],
                    kind="ticket_assigned",
                    title=f"{format_number(t.number)} assigned to you",
                    body=t.title,
                    link=_link(t),
                    exclude=p.id,
                )
    if t.status == TicketStatus.NEW and t.assignee_id is not None:
        _set_status(db, t, TicketStatus.TRIAGED, p.id)
    after = _snapshot(t)
    if after != before:
        t.updated_at = _now()
        _audit(db, p, t, "ticket.assigned", before, after)
        ticket_changed(db, t.tenant_id, t.id, "assigned")
    db.commit()
    return t


def escalate_ticket(db: Session, p: Principal, ticket_id: uuid.UUID, reason: str) -> Ticket:
    t = visible_ticket(db, p, ticket_id)
    staff = _is_staff(p)
    if not staff:
        if t.requester_id != p.id:
            raise Forbidden("You can only escalate your own tickets.")
        if t.escalation_level > 0:
            raise Conflict("This ticket has already been escalated.", code="already_escalated")
    if t.status not in _OPEN:
        raise Conflict("Only open tickets can be escalated.", code="invalid_transition")
    before = _snapshot(t)
    if t.status != TicketStatus.ESCALATED:
        _set_status(db, t, TicketStatus.ESCALATED, p.id)
    t.escalation_level += 1
    _history(
        db, t, p.id, "escalated", "escalation_level", t.escalation_level - 1, t.escalation_level
    )
    db.add(
        TicketComment(
            tenant_id=t.tenant_id,
            ticket_id=t.id,
            author_id=p.id,
            body=f"Escalated: {reason.strip()}",
        )
    )
    recipients = [t.assignee_id, *_group_member_ids(db, t.assignment_group_id)]
    if not any(recipients):
        recipients = list(_users_with_permission(db, t.tenant_id, "ticket.assign"))
    notify(
        db,
        tenant_id=t.tenant_id,
        user_ids=recipients,
        kind="ticket_escalated",
        title=f"{format_number(t.number)} escalated (level {t.escalation_level})",
        body=reason.strip()[:500],
        link=_link(t),
        exclude=p.id,
    )
    t.updated_at = _now()
    _audit(db, p, t, "ticket.escalated", before, {**_snapshot(t), "reason": reason.strip()})
    ticket_changed(db, t.tenant_id, t.id, "escalated")
    db.commit()
    return t


def resolve_ticket(
    db: Session,
    p: Principal,
    ticket_id: uuid.UUID,
    notes: str,
    used_suggestion_id: uuid.UUID | None,
) -> Ticket:
    t = _staff_ticket(db, p, ticket_id)
    before = _snapshot(t)
    if used_suggestion_id is not None:
        suggestion = db.get(AiSuggestion, used_suggestion_id)
        if suggestion is None or suggestion.ticket_id != t.id:
            raise ValidationFailed(
                "Unknown suggestion for this ticket.",
                details=[{"field": "used_suggestion_id", "issue": "not found"}],
            )
        suggestion.status, suggestion.decided_by_id, suggestion.decided_at = (
            "accepted",
            p.id,
            _now(),
        )
    take_over(db, t, p, always=True)
    _set_status(db, t, TicketStatus.RESOLVED, p.id)
    t.resolution_notes = notes.strip()
    t.updated_at = _now()
    notify(
        db,
        tenant_id=t.tenant_id,
        user_ids=[t.requester_id],
        kind="ticket_resolved",
        title=f"{format_number(t.number)} was resolved. How did we do?",
        body=notes.strip()[:500],
        link=_link(t),
        exclude=p.id,
    )
    _audit(db, p, t, "ticket.resolved", before, {**_snapshot(t), "sla_breached": t.sla_breached})
    ticket_changed(db, t.tenant_id, t.id, "resolved")
    db.commit()
    return t


def reopen_ticket(db: Session, p: Principal, ticket_id: uuid.UUID, reason: str) -> Ticket:
    t = visible_ticket(db, p, ticket_id)
    if not _is_staff(p) and t.requester_id != p.id:
        raise Forbidden("You can only reopen your own tickets.")
    if t.status != TicketStatus.RESOLVED:
        raise Conflict(
            "Only resolved tickets can be reopened."
            if t.status != TicketStatus.CLOSED
            else "Closed tickets cannot be reopened. Create a new ticket instead.",
            code="invalid_transition",
        )
    before = _snapshot(t)
    _set_status(db, t, TicketStatus.IN_PROGRESS, p.id)
    t.resolved_at = None
    t.sla_breached = t.resolution_due_at is not None and _now() > t.resolution_due_at
    _history(db, t, p.id, "reopened", None, None, None)
    db.add(
        TicketComment(
            tenant_id=t.tenant_id,
            ticket_id=t.id,
            author_id=p.id,
            body=f"Reopened: {reason.strip()}",
        )
    )
    notify(
        db,
        tenant_id=t.tenant_id,
        user_ids=[t.assignee_id, t.requester_id],
        kind="ticket_reopened",
        title=f"{format_number(t.number)} was reopened",
        body=reason.strip()[:500],
        link=_link(t),
        exclude=p.id,
    )
    t.updated_at = _now()
    _audit(db, p, t, "ticket.reopened", before, {**_snapshot(t), "reason": reason.strip()})
    ticket_changed(db, t.tenant_id, t.id, "reopened")
    db.commit()
    return t


def rate_ticket(
    db: Session, p: Principal, ticket_id: uuid.UUID, score: int, comment: str | None
) -> None:
    t = visible_ticket(db, p, ticket_id)
    if t.requester_id != p.id:
        raise Forbidden("Only the requester can rate a ticket.")
    if t.status not in (TicketStatus.RESOLVED, TicketStatus.CLOSED):
        raise Conflict("You can rate a ticket after it is resolved.", code="not_resolved")
    rating = db.scalar(select(SatisfactionRating).where(SatisfactionRating.ticket_id == t.id))
    if rating is None:
        rating = SatisfactionRating(
            tenant_id=t.tenant_id, ticket_id=t.id, rated_by_id=p.id, score=score, comment=comment
        )
        db.add(rating)
    else:
        rating.score, rating.comment = score, comment
    _history(db, t, p.id, "rated", "rating", None, score)
    _audit(db, p, t, "ticket.rated", after={"score": score})
    ticket_changed(db, t.tenant_id, t.id, "rated")
    db.commit()


def add_comment(
    db: Session, p: Principal, ticket_id: uuid.UUID, body: str, is_internal: bool
) -> TicketComment:
    t = visible_ticket(db, p, ticket_id)
    staff = _is_staff(p)
    if not staff and t.requester_id != p.id:
        raise Forbidden("You cannot comment on this ticket.")
    if is_internal and not p.can(INTERNAL):
        raise Forbidden("Only IT staff can add internal notes.")
    if t.status == TicketStatus.CLOSED:
        raise Conflict("Closed tickets cannot receive comments.", code="ticket_closed")
    comment = TicketComment(
        id=uuid.uuid4(),
        tenant_id=t.tenant_id,
        ticket_id=t.id,
        author_id=p.id,
        body=body.strip(),
        is_internal=is_internal,
    )
    db.add(comment)
    now = _now()
    _history(db, t, p.id, "internal_note_added" if is_internal else "comment_added")
    if staff and p.id != t.requester_id:
        take_over(db, t, p)
    if not is_internal and staff and p.id != t.requester_id:
        if t.first_response_at is None:
            t.first_response_at = now
        notify(
            db,
            tenant_id=t.tenant_id,
            user_ids=[t.requester_id],
            kind="ticket_comment",
            title=f"New reply on {format_number(t.number)}",
            body=body.strip()[:500],
            link=_link(t),
            exclude=p.id,
        )
    elif not is_internal:
        notify(
            db,
            tenant_id=t.tenant_id,
            user_ids=[t.assignee_id]
            if t.assignee_id
            else _group_member_ids(db, t.assignment_group_id),
            kind="ticket_comment",
            title=f"Requester replied on {format_number(t.number)}",
            body=body.strip()[:500],
            link=_link(t),
            exclude=p.id,
        )
        if t.status == TicketStatus.WAITING_ON_USER and p.id == t.requester_id:
            _set_status(db, t, TicketStatus.IN_PROGRESS, None, actor_type="system")
    t.updated_at = now
    _audit(
        db,
        p,
        t,
        "ticket.comment_added",
        after={"comment_id": str(comment.id), "is_internal": is_internal},
    )
    ticket_changed(db, t.tenant_id, t.id, "commented")
    db.commit()
    return comment


def add_attachment(
    db: Session,
    p: Principal,
    settings: Settings,
    ticket_id: uuid.UUID,
    stream: BinaryIO,
    filename: str | None,
) -> TicketAttachment:
    t = visible_ticket(db, p, ticket_id)
    if not _is_staff(p) and t.requester_id != p.id:
        raise Forbidden("You cannot add files to this ticket.")
    if t.status == TicketStatus.CLOSED:
        raise Conflict("Closed tickets cannot receive files.", code="ticket_closed")
    stored = LocalStorage(settings).save(stream, filename, prefix=f"tickets/{t.id}")
    att = TicketAttachment(
        id=uuid.uuid4(),
        tenant_id=t.tenant_id,
        ticket_id=t.id,
        uploaded_by_id=p.id,
        original_filename=stored.filename,
        storage_key=stored.storage_key,
        content_type=stored.content_type,
        size_bytes=stored.size_bytes,
        sha256=stored.sha256,
    )
    db.add(att)
    _history(db, t, p.id, "attachment_added", "attachment", None, stored.filename)
    _audit(
        db,
        p,
        t,
        "ticket.attachment_uploaded",
        after={
            "attachment_id": str(att.id),
            "sha256": stored.sha256,
            "size_bytes": stored.size_bytes,
        },
    )
    db.commit()
    return att


def get_attachment(
    db: Session, p: Principal, ticket_id: uuid.UUID, attachment_id: uuid.UUID
) -> TicketAttachment:
    t = visible_ticket(db, p, ticket_id)
    att = db.get(TicketAttachment, attachment_id)
    if att is None or att.ticket_id != t.id:
        raise NotFound("Attachment not found.")
    return att


def history(db: Session, p: Principal, ticket_id: uuid.UUID) -> list[TicketHistory]:
    t = visible_ticket(db, p, ticket_id)
    stmt = select(TicketHistory).where(TicketHistory.ticket_id == t.id)
    if not p.can(INTERNAL):
        # Internal notes and automation runs (account names, hosts) are for IT staff only.
        stmt = stmt.where(
            TicketHistory.event != "internal_note_added",
            TicketHistory.event.not_like("automation\\_%"),
        )
    return list(db.scalars(stmt.order_by(TicketHistory.created_at, TicketHistory.id)))


def links(db: Session, p: Principal, ticket_id: uuid.UUID) -> list[tuple[TicketLink, Ticket, str]]:
    t = visible_ticket(db, p, ticket_id)
    out: list[tuple[TicketLink, Ticket, str]] = []
    rows = db.execute(
        select(TicketLink, Ticket)
        .join(Ticket, Ticket.id == TicketLink.target_ticket_id)
        .where(TicketLink.source_ticket_id == t.id)
    )
    out.extend((link, other, "outgoing") for link, other in rows)
    rows = db.execute(
        select(TicketLink, Ticket)
        .join(Ticket, Ticket.id == TicketLink.source_ticket_id)
        .where(TicketLink.target_ticket_id == t.id)
    )
    out.extend((link, other, "incoming") for link, other in rows)
    return [row for row in out if can_see(db, p, row[1])]


def link_tickets(
    db: Session, p: Principal, ticket_id: uuid.UUID, target_id: uuid.UUID, link_type: str
) -> TicketLink:
    t = _staff_ticket(db, p, ticket_id)
    if target_id == t.id:
        raise ValidationFailed(
            "A ticket cannot be linked to itself.",
            details=[{"field": "target_ticket_id", "issue": "same ticket"}],
        )
    target = visible_ticket(db, p, target_id)
    link = TicketLink(
        tenant_id=t.tenant_id,
        source_ticket_id=t.id,
        target_ticket_id=target.id,
        link_type=link_type,
        created_by="user",
    )
    db.add(link)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("These tickets are already linked this way.", code="already_linked") from exc
    _history(db, t, p.id, "linked", link_type, None, format_number(target.number))
    _audit(db, p, t, "ticket.linked", after={"target": str(target.id), "link_type": link_type})
    db.commit()
    return link
