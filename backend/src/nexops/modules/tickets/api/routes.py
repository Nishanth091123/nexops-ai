"""/tickets, /ticket-categories and /assignment-groups endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Header, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select

from nexops.api.deps import AppSettings, CurrentPrincipal, DbSession, Principal, require
from nexops.core import idempotency, rate_limit
from nexops.core.errors import NotFound
from nexops.core.storage import LocalStorage
from nexops.modules.identity.infrastructure.models import User
from nexops.modules.tickets.api.schemas import (
    AssignmentGroupOut,
    AssignRequest,
    AttachmentOut,
    CategoryOut,
    CommentCreate,
    CommentOut,
    HistoryEntry,
    LinkRequest,
    RatingRequest,
    ReasonRequest,
    RelatedTicket,
    ResolveRequest,
    SubcategoryOut,
    TicketCreate,
    TicketDetail,
    TicketPage,
    TicketQueues,
    TicketUpdate,
    UserRef,
)
from nexops.modules.tickets.application import serializers
from nexops.modules.tickets.application import service as tickets
from nexops.modules.tickets.domain.constants import Priority, TicketStatus
from nexops.modules.tickets.infrastructure.models import (
    AssignmentGroup,
    Ticket,
    TicketCategory,
    assignment_group_members,
)
from nexops.worker import dispatch

router = APIRouter()

Reader = Annotated[Principal, Depends(require("ticket.read.own", "ticket.read.all"))]
Creator = Annotated[Principal, Depends(require("ticket.create"))]
Updater = Annotated[Principal, Depends(require("ticket.update"))]
Assigner = Annotated[Principal, Depends(require("ticket.assign"))]
StaffReader = Annotated[Principal, Depends(require("ticket.read.all"))]


def _detail(db: DbSession, p: Principal, ticket_id: uuid.UUID) -> TicketDetail:
    t = tickets.visible_ticket(db, p, ticket_id)
    return serializers.detail(db, t, include_internal=p.can("ticket.note.internal"))


@router.get("/tickets", operation_id="listTickets", tags=["Tickets"])
def list_tickets(
    p: Reader,
    db: DbSession,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status: Annotated[list[TicketStatus] | None, Query()] = None,
    priority: Annotated[list[Priority] | None, Query()] = None,
    category_id: uuid.UUID | None = None,
    assignee_id: Annotated[str | None, Query(max_length=36)] = None,
    group_id: uuid.UUID | None = None,
    sla: Literal["breached", "at_risk", "ok"] | None = None,
    sort: Literal["created_at", "-created_at", "priority", "resolution_due_at"] = "-created_at",
    my_groups: bool = False,
    department_id: uuid.UUID | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
) -> TicketPage:
    rows, next_cursor = tickets.list_tickets(
        db,
        p,
        q=q,
        statuses=[s.value for s in status or []],
        priorities=[x.value for x in priority or []],
        category_id=category_id,
        assignee=assignee_id,
        group_id=group_id,
        sla=sla,
        sort=sort,
        cursor=cursor,
        limit=limit,
        my_groups=my_groups,
        department_id=department_id,
        created_from=created_from,
        created_to=created_to,
    )
    return TicketPage(
        items=serializers.summaries(db, rows, include_predictions=p.can("ticket.read.all")),
        next_cursor=next_cursor,
    )


@router.post(
    "/tickets", operation_id="createTicket", tags=["Tickets"], status_code=status.HTTP_201_CREATED
)
def create_ticket(
    body: TicketCreate,
    p: Creator,
    db: DbSession,
    idempotency_key: Annotated[str | None, Header(max_length=64)] = None,
) -> TicketDetail:
    existing = idempotency.lookup("ticket", p.id, idempotency_key)
    if existing:
        return _detail(db, p, existing)
    rate_limit.hit(f"ticket_create:{p.id}", limit=30, window_seconds=600)
    t = tickets.create_ticket(db, p, body)
    idempotency.remember("ticket", p.id, idempotency_key, t.id)
    dispatch.classify_ticket(str(t.id))  # AI suggestion for IT staff to review; never auto-applied
    return _detail(db, p, t.id)


@router.get("/tickets/queues", operation_id="getTicketQueues", tags=["Tickets"])
def ticket_queues(p: StaffReader, db: DbSession) -> TicketQueues:
    """Open-ticket counts for the agent workspace: mine, my groups, unassigned, SLA at risk..."""
    return TicketQueues(**tickets.queue_counts(db, p))


@router.get("/tickets/{ticket_id}", operation_id="getTicket", tags=["Tickets"])
def get_ticket(ticket_id: uuid.UUID, p: Reader, db: DbSession) -> TicketDetail:
    return _detail(db, p, ticket_id)


@router.patch("/tickets/{ticket_id}", operation_id="updateTicket", tags=["Tickets"])
def update_ticket(
    ticket_id: uuid.UUID, body: TicketUpdate, p: Updater, db: DbSession
) -> TicketDetail:
    tickets.update_ticket(db, p, ticket_id, body)
    return _detail(db, p, ticket_id)


@router.post("/tickets/{ticket_id}/assign", operation_id="assignTicket", tags=["Tickets"])
def assign_ticket(
    ticket_id: uuid.UUID, body: AssignRequest, p: Assigner, db: DbSession
) -> TicketDetail:
    tickets.assign_ticket(db, p, ticket_id, body)
    return _detail(db, p, ticket_id)


@router.post("/tickets/{ticket_id}/escalate", operation_id="escalateTicket", tags=["Tickets"])
def escalate_ticket(
    ticket_id: uuid.UUID, body: ReasonRequest, p: CurrentPrincipal, db: DbSession
) -> TicketDetail:
    tickets.escalate_ticket(db, p, ticket_id, body.reason)
    return _detail(db, p, ticket_id)


@router.post("/tickets/{ticket_id}/resolve", operation_id="resolveTicket", tags=["Tickets"])
def resolve_ticket(
    ticket_id: uuid.UUID, body: ResolveRequest, p: Updater, db: DbSession
) -> TicketDetail:
    tickets.resolve_ticket(db, p, ticket_id, body.resolution_notes, body.used_suggestion_id)
    return _detail(db, p, ticket_id)


@router.post("/tickets/{ticket_id}/reopen", operation_id="reopenTicket", tags=["Tickets"])
def reopen_ticket(
    ticket_id: uuid.UUID, body: ReasonRequest, p: CurrentPrincipal, db: DbSession
) -> TicketDetail:
    tickets.reopen_ticket(db, p, ticket_id, body.reason)
    return _detail(db, p, ticket_id)


@router.put(
    "/tickets/{ticket_id}/rating",
    operation_id="rateTicket",
    tags=["Tickets"],
    status_code=status.HTTP_204_NO_CONTENT,
)
def rate_ticket(
    ticket_id: uuid.UUID, body: RatingRequest, p: CurrentPrincipal, db: DbSession
) -> Response:
    tickets.rate_ticket(db, p, ticket_id, body.score, body.comment)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/tickets/{ticket_id}/comments",
    operation_id="addComment",
    tags=["Tickets"],
    status_code=status.HTTP_201_CREATED,
)
def add_comment(ticket_id: uuid.UUID, body: CommentCreate, p: Reader, db: DbSession) -> CommentOut:
    rate_limit.hit(f"comment:{p.id}", limit=60, window_seconds=300)
    c = tickets.add_comment(db, p, ticket_id, body.body, body.is_internal)
    return CommentOut(
        id=c.id,
        author=UserRef(id=p.id, full_name=p.user.full_name),
        body=c.body,
        is_internal=c.is_internal,
        is_ai_generated=c.is_ai_generated,
        author_role=(
            "requester"
            if (t := db.get(Ticket, ticket_id)) is not None and t.requester_id == p.id
            else "manager"
            if p.can("ticket.read.all_groups")
            else "engineer"
            if p.can("ticket.update")
            else "requester"
        ),
        created_at=c.created_at,
    )


@router.post(
    "/tickets/{ticket_id}/attachments",
    operation_id="uploadAttachment",
    tags=["Tickets"],
    status_code=status.HTTP_201_CREATED,
)
def upload_attachment(
    ticket_id: uuid.UUID,
    p: Reader,
    db: DbSession,
    settings: AppSettings,
    file: Annotated[UploadFile, File()],
) -> AttachmentOut:
    rate_limit.hit(f"upload:{p.id}", limit=30, window_seconds=600)
    a = tickets.add_attachment(db, p, settings, ticket_id, file.file, file.filename)
    return AttachmentOut(
        id=a.id,
        filename=a.original_filename,
        content_type=a.content_type,
        size_bytes=a.size_bytes,
        created_at=a.created_at,
    )


@router.get(
    "/tickets/{ticket_id}/attachments/{attachment_id}",
    operation_id="downloadAttachment",
    tags=["Tickets"],
    response_class=FileResponse,
)
def download_attachment(
    ticket_id: uuid.UUID, attachment_id: uuid.UUID, p: Reader, db: DbSession, settings: AppSettings
) -> FileResponse:
    a = tickets.get_attachment(db, p, ticket_id, attachment_id)
    path = LocalStorage(settings).path_for(a.storage_key)
    if not path.exists():
        raise NotFound("The file is no longer available.")
    return FileResponse(
        path,
        media_type=a.content_type,
        filename=a.original_filename,
        content_disposition_type="attachment",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@router.get("/tickets/{ticket_id}/history", operation_id="getTicketHistory", tags=["Tickets"])
def get_history(ticket_id: uuid.UUID, p: Reader, db: DbSession) -> list[HistoryEntry]:
    rows = tickets.history(db, p, ticket_id)
    ids = {r.actor_id for r in rows if r.actor_id}
    names = (
        dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all())
        if ids
        else {}
    )
    return [
        HistoryEntry(
            event=r.event,
            actor_type=r.actor_type,
            actor=UserRef(id=r.actor_id, full_name=names.get(r.actor_id, "Deleted user"))
            if r.actor_id
            else None,
            field=r.field,
            old_value=r.old_value,
            new_value=r.new_value,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get(
    "/tickets/{ticket_id}/related", operation_id="getRelatedTickets", tags=["Ticket Intelligence"]
)
def get_related(ticket_id: uuid.UUID, p: StaffReader, db: DbSession) -> list[RelatedTicket]:
    rows = tickets.links(db, p, ticket_id)
    sums = serializers.summaries(db, [other for _, other, _ in rows])
    return [
        RelatedTicket(
            ticket=s, relation=link.link_type, similarity=link.similarity, direction=direction
        )
        for (link, _, direction), s in zip(rows, sums, strict=True)
    ]


@router.post(
    "/tickets/{ticket_id}/related",
    operation_id="linkTickets",
    tags=["Ticket Intelligence"],
    status_code=status.HTTP_201_CREATED,
)
def link_tickets(ticket_id: uuid.UUID, body: LinkRequest, p: Updater, db: DbSession) -> Response:
    tickets.link_tickets(db, p, ticket_id, body.target_ticket_id, body.link_type)
    return Response(status_code=status.HTTP_201_CREATED)


@router.get("/ticket-categories", operation_id="listCategories", tags=["Tickets"])
def list_categories(p: CurrentPrincipal, db: DbSession) -> list[CategoryOut]:
    return category_tree(db, p.tenant_id, include_inactive=p.can("category.manage"))


def category_tree(
    db: DbSession, tenant_id: uuid.UUID, *, include_inactive: bool
) -> list[CategoryOut]:
    rows = list(
        db.scalars(
            select(TicketCategory)
            .where(TicketCategory.tenant_id == tenant_id)
            .order_by(TicketCategory.name)
        )
    )
    children: dict[uuid.UUID, list[SubcategoryOut]] = {}
    for c in rows:
        if c.parent_id and (c.is_active or include_inactive):
            children.setdefault(c.parent_id, []).append(
                SubcategoryOut(
                    id=c.id, name=c.name, is_active=c.is_active, default_group_id=c.default_group_id
                )
            )
    return [
        CategoryOut(
            id=c.id,
            name=c.name,
            description=c.description,
            is_active=c.is_active,
            default_group_id=c.default_group_id,
            subcategories=children.get(c.id, []),
        )
        for c in rows
        if c.parent_id is None and (c.is_active or include_inactive)
    ]


@router.get("/assignment-groups", operation_id="listAssignmentGroups", tags=["Tickets"])
def list_groups(p: StaffReader, db: DbSession) -> list[AssignmentGroupOut]:
    groups = list(
        db.scalars(
            select(AssignmentGroup)
            .where(AssignmentGroup.tenant_id == p.tenant_id)
            .order_by(AssignmentGroup.name)
        )
    )
    members = db.execute(
        select(assignment_group_members.c.group_id, User.id, User.full_name)
        .join(User, User.id == assignment_group_members.c.user_id)
        .where(User.status == "active")
        .order_by(User.full_name)
    ).all()
    by_group: dict[uuid.UUID, list[UserRef]] = {}
    for gid, uid, name in members:
        by_group.setdefault(gid, []).append(UserRef(id=uid, full_name=name))
    return [
        AssignmentGroupOut(
            id=g.id, name=g.name, description=g.description, members=by_group.get(g.id, [])
        )
        for g in groups
    ]
