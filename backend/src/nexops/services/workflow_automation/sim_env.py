"""The labelled simulated IT environment that automation workflows act on (ADR 0003).

Accounts mirror the platform's own users (same names and emails) so a ticket from Karthik can
lead to "unlock karthik's account". Hosts and printers are fictional. Nothing here is real.
"""

from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from nexops.modules.identity.infrastructure.models import User
from nexops.services.workflow_automation.models import SimAccount, SimHost, SimPrinter

HOSTS: tuple[tuple[str, bool, dict[str, str]], ...] = (
    ("web-01", True, {"nginx": "running", "intranet-portal": "running"}),
    ("app-srv-01", True, {"payroll-api": "stopped", "crm-sync": "running"}),
    ("print-srv-01", True, {"print-spooler": "running"}),
    ("vpn-gw-01", True, {"vpn-gateway": "running"}),
    # Offline on purpose: shows a failed execution and the retry path.
    ("legacy-app-02", False, {"legacy-erp": "stopped"}),
)

PRINTERS: tuple[tuple[str, str, int, str], ...] = (
    ("PRN-HQ-1F-01", "HQ, floor 1", 0, "ready"),
    ("PRN-HQ-2F-01", "HQ, floor 2", 14, "stuck"),
    ("PRN-BLR-3F-02", "Bengaluru office, floor 3", 3, "ready"),
)

# Accounts that start locked, so the demo has something to unlock.
LOCKED_BY_DEFAULT = ("karthik.subramanian@demo.example.com",)


def _groups(email: str) -> list[str]:
    """Deterministic, varied starting groups."""
    h = int(hashlib.sha256(email.encode()).hexdigest(), 16)
    extra = [g for i, g in enumerate(("vpn-users", "sales-crm", "engineering-wiki")) if h >> i & 1]
    return sorted({"all-staff", *extra})


def reset(db: Session, tenant_id: uuid.UUID) -> dict[str, int]:
    """Restore the simulated environment to its starting state (admin action, audited)."""
    for model in (SimAccount, SimHost, SimPrinter):
        db.execute(delete(model).where(model.tenant_id == tenant_id))
    users = db.scalars(select(User).where(User.tenant_id == tenant_id).order_by(User.email))
    accounts = 0
    for u in users:
        locked = u.email.lower() in LOCKED_BY_DEFAULT
        db.add(
            SimAccount(
                tenant_id=tenant_id,
                email=u.email.lower(),
                display_name=u.full_name,
                locked=locked,
                disabled=False,
                failed_sign_ins=5 if locked else 0,
                groups=_groups(u.email.lower()),
            )
        )
        accounts += 1
    for name, online, services in HOSTS:
        db.add(SimHost(tenant_id=tenant_id, name=name, online=online, services=dict(services)))
    for name, location, queued, status in PRINTERS:
        db.add(
            SimPrinter(
                tenant_id=tenant_id, name=name, location=location, queued_jobs=queued, status=status
            )
        )
    db.flush()
    return {"accounts": accounts, "hosts": len(HOSTS), "printers": len(PRINTERS)}


def ensure(db: Session, tenant_id: uuid.UUID) -> None:
    """Create the environment the first time automation is used in a tenant."""
    if not db.scalar(select(func.count()).where(SimHost.tenant_id == tenant_id)):
        reset(db, tenant_id)
        return
    # New platform users get a simulated account too.
    known = set(db.scalars(select(SimAccount.email).where(SimAccount.tenant_id == tenant_id)))
    for u in db.scalars(select(User).where(User.tenant_id == tenant_id)):
        if u.email.lower() not in known:
            db.add(
                SimAccount(
                    tenant_id=tenant_id,
                    email=u.email.lower(),
                    display_name=u.full_name,
                    groups=_groups(u.email.lower()),
                )
            )
    db.flush()
