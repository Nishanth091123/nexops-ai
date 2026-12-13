"""Copilot action proposals: suggest ONE catalogue workflow, never run it.

The model only picks a workflow key and target names. The server validates them against the
code catalogue and the simulated environment, exactly as a typed-in request would be. The UI
shows a card; nothing happens until the user clicks "Submit for approval", and then an approver
still has to approve it (read-only checks excepted).
"""

from __future__ import annotations

import re
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexops.ai_platform.gateway import get_gateway
from nexops.ai_platform.prompts import PROPOSE_ACTION, prompt_version_id
from nexops.core.errors import AppError
from nexops.modules.identity.application.principal import Principal
from nexops.services.workflow_automation import catalogue, sim_env
from nexops.services.workflow_automation.models import (
    AutomationWorkflow,
    SimAccount,
    SimHost,
    SimPrinter,
)

log = structlog.get_logger(__name__)

# Only messages that talk about something a workflow can fix are sent for a proposal; the rest
# skip the extra model call.
ACTION_HINT = re.compile(
    r"\b(unlock|locked|lock(ed)? out|reset|password|group|access to|restart|service|down|"
    r"printer|print|queue|disable|compromised|account status|sign[- ]?in)\b",
    re.IGNORECASE,
)
MAX_ACCOUNTS_IN_PROMPT = 200


def _context(db: Session, p: Principal) -> tuple[dict[str, str], dict[str, str]]:
    """Prompt values, plus the account id -> email map.

    Emails would be redacted before reaching the model, so accounts are listed by short ids
    (acct-001 = Karthik Subramanian) and the server maps the chosen id back to the email.
    """
    t = p.tenant_id
    accounts = db.execute(
        select(SimAccount.email, SimAccount.display_name)
        .where(SimAccount.tenant_id == t)
        .order_by(SimAccount.email)
        .limit(MAX_ACCOUNTS_IN_PROMPT)
    ).all()
    hosts = db.scalars(select(SimHost).where(SimHost.tenant_id == t).order_by(SimHost.name))
    printers = db.scalars(
        select(SimPrinter.name).where(SimPrinter.tenant_id == t).order_by(SimPrinter.name)
    )
    enabled = set(
        db.scalars(
            select(AutomationWorkflow.key).where(
                AutomationWorkflow.tenant_id == t, AutomationWorkflow.enabled.is_(True)
            )
        )
    )
    ids = {f"acct-{i:03d}": email for i, (email, _) in enumerate(accounts, start=1)}
    me = next((k for k, e in ids.items() if e == p.user.email.lower()), None)
    prompt = {
        "workflows": "\n".join(
            f"- {d.key}: {d.description} Parameters: {', '.join(d.params_model.model_fields)}."
            for d in catalogue.WORKFLOWS.values()
            if d.key in enabled
        ),
        "accounts": "; ".join(
            f"acct-{i:03d} = {name}" for i, (_, name) in enumerate(accounts, start=1)
        ),
        "hosts": "; ".join(f"{h.name} ({', '.join(h.services)})" for h in hosts),
        "printers": ", ".join(printers),
        "groups": ", ".join(catalogue.ALLOWED_GROUPS),
        "me": f"{p.user.full_name}" + (f" ({me})" if me else ""),
    }
    return prompt, ids


def propose(db: Session, p: Principal, question: str) -> dict[str, Any] | None:
    """Return a validated proposal, or None (no fit, invalid suggestion, or AI unavailable)."""
    if not p.can("automation.request") or not ACTION_HINT.search(question):
        return None
    gateway = get_gateway()
    if not gateway.configured:
        return None
    from nexops.services.workflow_automation.service import sync_workflows

    sync_workflows(db, p.tenant_id)
    sim_env.ensure(db, p.tenant_id)
    pv = prompt_version_id(db, PROPOSE_ACTION)
    db.commit()
    values, accounts = _context(db, p)
    try:
        data, _ = gateway.generate(
            PROPOSE_ACTION,
            {**values, "question": question[:2000]},
            tenant_id=p.tenant_id,
            user_id=p.id,
            service="copilot_action",
            prompt_version_id=pv,
            json_output=True,
        )
    except AppError as exc:
        log.warning("action_proposal_failed", code=exc.code)
        return None
    key = str(data.get("workflow_key") or "none")
    d = catalogue.WORKFLOWS.get(key)
    if d is None:
        return None
    wf = db.scalar(
        select(AutomationWorkflow).where(
            AutomationWorkflow.tenant_id == p.tenant_id, AutomationWorkflow.key == key
        )
    )
    if wf is None or not wf.enabled:
        return None
    data = {**data, "account_email": accounts.get(str(data.get("account") or ""))}
    raw = {f: data.get(f) for f in d.params_model.model_fields if data.get(f) not in (None, "")}
    try:
        parsed = d.parse(raw)
        d.check_targets(db, p.tenant_id, parsed)
    except AppError:
        # The model named something that does not exist or is not allowed: show nothing.
        log.info("action_proposal_rejected", workflow=key)
        return None
    justification = str(data.get("justification") or "").strip()[:500]
    return {
        "workflow_key": d.key,
        "workflow_name": d.name,
        "risk_level": d.risk_level,
        "requires_approval": d.requires_approval,
        "params": parsed.model_dump(mode="json"),
        "justification": justification or f"Suggested by Copilot: {d.name}.",
        "simulated": True,
    }
