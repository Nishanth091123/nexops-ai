"""Create in-app notifications and push them to connected clients after commit."""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy.orm import Session

from nexops.core.events import queue_event, staff_channel, user_channel
from nexops.modules.notifications.infrastructure.models import Notification


def notify(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    user_ids: Iterable[uuid.UUID | None],
    kind: str,
    title: str,
    body: str | None = None,
    link: str | None = None,
    exclude: uuid.UUID | None = None,
) -> None:
    """Notify each distinct user once, skipping ``exclude`` (usually the actor)."""
    recipients = {uid for uid in user_ids if uid is not None and uid != exclude}
    for uid in recipients:
        note = Notification(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            user_id=uid,
            kind=kind,
            title=title[:200],
            body=body,
            link=link,
        )
        db.add(note)
        queue_event(
            db, [user_channel(uid)], "notification", {"id": str(note.id), "title": note.title}
        )


def ticket_changed(db: Session, tenant_id: uuid.UUID, ticket_id: uuid.UUID, event: str) -> None:
    """Tell staff dashboards and queues to refetch (metrics are recomputed from the database)."""
    queue_event(
        db,
        [staff_channel(tenant_id)],
        "ticket_changed",
        {"ticket_id": str(ticket_id), "event": event},
    )
