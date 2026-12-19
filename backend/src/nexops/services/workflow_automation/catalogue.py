"""The allowlisted workflow catalogue (ADR 0003).

Every action the platform can take is defined here, in code: a typed parameter model, a risk
level and a fixed list of steps. There is no generic "run command" workflow, and neither a user
nor the AI can add one. Steps only change the labelled simulated IT environment (``sim_*``
tables); no real directory, server or printer is touched.

Steps are idempotent (running one twice leaves the same state), so a failed execution can be
retried from the start.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nexops.core.errors import ValidationFailed
from nexops.core.invariants import InvariantError
from nexops.services.workflow_automation.models import SimAccount, SimHost, SimPrinter

RiskLevel = Literal["read_only", "low", "medium", "high"]

# Groups a workflow may add someone to. Privileged groups (domain admins and the like) are
# deliberately absent: no workflow can grant them.
ALLOWED_GROUPS = (
    "all-staff",
    "vpn-users",
    "sales-crm",
    "finance-reports",
    "engineering-wiki",
    "printers-floor2",
)


class StepFailed(Exception):
    """A step could not complete; the message is shown in the execution log."""


@dataclass
class Context:
    db: Session
    tenant_id: uuid.UUID
    params: dict[str, Any]
    result: dict[str, Any] = field(default_factory=dict)
    state: dict[str, Any] = field(default_factory=dict)


Step = tuple[str, Callable[[Context], str]]


@dataclass(frozen=True)
class WorkflowDef:
    key: str
    name: str
    description: str
    risk_level: RiskLevel
    params_model: type[BaseModel]
    steps: tuple[Step, ...]
    # Extra checks against the simulated environment, run when the request is created.
    check_targets: Callable[[Session, uuid.UUID, BaseModel], None]

    @property
    def requires_approval(self) -> bool:
        return self.risk_level != "read_only"

    @property
    def approver_permission(self) -> str:
        """High-risk workflows need an approver who can also configure automation."""
        return "automation.configure" if self.risk_level == "high" else "automation.approve"

    def params_schema(self) -> dict[str, Any]:
        return self.params_model.model_json_schema()

    def parse(self, raw: dict[str, Any]) -> BaseModel:
        try:
            return self.params_model.model_validate(raw)
        except ValidationError as exc:
            raise ValidationFailed(
                "The workflow parameters are not valid.",
                details=[
                    {"field": ".".join(str(p) for p in e["loc"]) or "params", "issue": e["msg"]}
                    for e in exc.errors()
                ],
            ) from exc


# ------------------------------------------------------------------ parameter models


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AccountParams(_Params):
    account_email: EmailStr = Field(description="Email of the simulated directory account")


class GroupParams(AccountParams):
    group: Literal[ALLOWED_GROUPS] = Field(  # type: ignore[valid-type]
        description="Group to add the account to (allowlisted groups only)"
    )


class ServiceParams(_Params):
    host: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9][a-z0-9-]*$")
    service: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9][a-z0-9-]*$")


class PrinterParams(_Params):
    printer: str = Field(min_length=2, max_length=80, pattern=r"^[A-Z0-9][A-Z0-9-]*$")


class DisableParams(AccountParams):
    reason: str = Field(min_length=5, max_length=500)


# ------------------------------------------------------------------ target lookups


def _account(db: Session, tenant_id: uuid.UUID, email: str) -> SimAccount | None:
    return db.scalar(
        select(SimAccount).where(
            SimAccount.tenant_id == tenant_id, func.lower(SimAccount.email) == email.lower()
        )
    )


def _host(db: Session, tenant_id: uuid.UUID, name: str) -> SimHost | None:
    return db.scalar(select(SimHost).where(SimHost.tenant_id == tenant_id, SimHost.name == name))


def _printer(db: Session, tenant_id: uuid.UUID, name: str) -> SimPrinter | None:
    return db.scalar(
        select(SimPrinter).where(SimPrinter.tenant_id == tenant_id, SimPrinter.name == name)
    )


def _unknown(field_name: str, what: str) -> ValidationFailed:
    return ValidationFailed(
        f"No {what} with that name in the simulated environment.",
        details=[{"field": field_name, "issue": f"unknown {what}"}],
    )


def _check_account(db: Session, tenant_id: uuid.UUID, p: BaseModel) -> None:
    if not isinstance(p, AccountParams):
        raise InvariantError("expected AccountParams")
    if _account(db, tenant_id, p.account_email) is None:
        raise _unknown("account_email", "account")


def _check_service(db: Session, tenant_id: uuid.UUID, p: BaseModel) -> None:
    if not isinstance(p, ServiceParams):
        raise InvariantError("expected ServiceParams")
    host = _host(db, tenant_id, p.host)
    if host is None:
        raise _unknown("host", "host")
    if p.service not in host.services:
        raise _unknown("service", "service on that host")


def _check_printer(db: Session, tenant_id: uuid.UUID, p: BaseModel) -> None:
    if not isinstance(p, PrinterParams):
        raise InvariantError("expected PrinterParams")
    if _printer(db, tenant_id, p.printer) is None:
        raise _unknown("printer", "printer")


# ------------------------------------------------------------------ steps


def _now() -> datetime:
    return datetime.now(UTC)


def _find_account(ctx: Context) -> str:
    acc = _account(ctx.db, ctx.tenant_id, ctx.params["account_email"])
    if acc is None:
        raise StepFailed("Account not found in the simulated directory.")
    ctx.state["account"] = acc
    return f"Found {acc.display_name} <{acc.email}>."


def _acc(ctx: Context) -> SimAccount:
    acc: SimAccount = ctx.state["account"]
    return acc


def _report_status(ctx: Context) -> str:
    acc = _acc(ctx)
    ctx.result.update(
        account=acc.email,
        locked=acc.locked,
        disabled=acc.disabled,
        failed_sign_ins=acc.failed_sign_ins,
        groups=sorted(acc.groups),
        password_reset_at=acc.password_reset_at.isoformat() if acc.password_reset_at else None,
    )
    state = "disabled" if acc.disabled else "locked" if acc.locked else "active"
    return (
        f"Account is {state}; {acc.failed_sign_ins} failed sign-ins; "
        f"groups: {', '.join(sorted(acc.groups)) or 'none'}."
    )


def _require_enabled(ctx: Context) -> str:
    if _acc(ctx).disabled:
        raise StepFailed("The account is disabled. Unlocking a disabled account is not allowed.")
    return "Account is enabled."


def _unlock(ctx: Context) -> str:
    acc = _acc(ctx)
    was = acc.locked
    acc.locked, acc.failed_sign_ins = False, 0
    return "Lock cleared and failed sign-in count reset." if was else "Account was not locked."


def _verify_unlocked(ctx: Context) -> str:
    acc = _acc(ctx)
    ctx.db.flush()
    ctx.db.refresh(acc)
    if acc.locked:
        raise StepFailed("Account is still locked.")
    ctx.result.update(account=acc.email, locked=False)
    return "Verified: account is unlocked."


def _force_reset(ctx: Context) -> str:
    acc = _acc(ctx)
    acc.password_reset_at = _now()
    acc.locked, acc.failed_sign_ins = False, 0
    # No password is generated, stored or shown anywhere. The user sets a new one themselves.
    ctx.result.update(account=acc.email, must_change_password=True)
    return "Password marked expired: the user must choose a new one at next sign-in."


def _revoke_sessions(ctx: Context) -> str:
    return "Active sessions revoked in the simulated directory."


def _check_not_member(ctx: Context) -> str:
    group = ctx.params["group"]
    if group in _acc(ctx).groups:
        ctx.state["already_member"] = True
        return f"Already a member of {group}; nothing to change."
    return f"Not yet a member of {group}."


def _add_group(ctx: Context) -> str:
    if ctx.state.get("already_member"):
        return "Skipped (already a member)."
    acc = _acc(ctx)
    acc.groups = sorted({*acc.groups, ctx.params["group"]})
    return f"Added to {ctx.params['group']}."


def _verify_member(ctx: Context) -> str:
    acc = _acc(ctx)
    if ctx.params["group"] not in acc.groups:
        raise StepFailed("Group membership was not applied.")
    ctx.result.update(account=acc.email, groups=sorted(acc.groups))
    return f"Verified: member of {ctx.params['group']}."


def _disable(ctx: Context) -> str:
    acc = _acc(ctx)
    acc.disabled = True
    ctx.result.update(account=acc.email, disabled=True, reason=ctx.params["reason"])
    return "Account disabled; the user can no longer sign in."


def _verify_disabled(ctx: Context) -> str:
    if not _acc(ctx).disabled:
        raise StepFailed("Account is still enabled.")
    return "Verified: account is disabled."


def _check_host(ctx: Context) -> str:
    host = _host(ctx.db, ctx.tenant_id, ctx.params["host"])
    if host is None:
        raise StepFailed("Host not found in the simulated environment.")
    if not host.online:
        raise StepFailed(
            f"{host.name} is not reachable (offline). Bring the host back first, then retry."
        )
    if ctx.params["service"] not in host.services:
        raise StepFailed(f"Service {ctx.params['service']} is not installed on {host.name}.")
    ctx.state["host"] = host
    return (
        f"{host.name} is online; {ctx.params['service']} is {host.services[ctx.params['service']]}."
    )


def _set_service(state: str) -> Callable[[Context], str]:
    def run(ctx: Context) -> str:
        host: SimHost = ctx.state["host"]
        host.services = {**host.services, ctx.params["service"]: state}
        return f"{ctx.params['service']} {state}."

    return run


def _health_check(ctx: Context) -> str:
    host: SimHost = ctx.state["host"]
    status = host.services.get(ctx.params["service"])
    if status != "running":
        raise StepFailed(f"Health check failed: service is {status}.")
    ctx.result.update(host=host.name, service=ctx.params["service"], status="running")
    return "Health check passed: service is running."


def _check_printer_step(ctx: Context) -> str:
    printer = _printer(ctx.db, ctx.tenant_id, ctx.params["printer"])
    if printer is None:
        raise StepFailed("Printer not found in the simulated environment.")
    ctx.state["printer"] = printer
    return (
        f"{printer.name} ({printer.location}): {printer.queued_jobs} queued jobs, {printer.status}."
    )


def _clear_queue(ctx: Context) -> str:
    printer: SimPrinter = ctx.state["printer"]
    cleared = printer.queued_jobs
    printer.queued_jobs, printer.status = 0, "ready"
    ctx.result.update(printer=printer.name, cleared_jobs=cleared)
    return f"Cleared {cleared} queued jobs; printer reset to ready."


def _verify_printer(ctx: Context) -> str:
    printer: SimPrinter = ctx.state["printer"]
    if printer.queued_jobs or printer.status != "ready":
        raise StepFailed("Queue is not empty.")
    return "Verified: queue empty, printer ready."


# ------------------------------------------------------------------ catalogue

WORKFLOWS: dict[str, WorkflowDef] = {
    w.key: w
    for w in (
        WorkflowDef(
            key="check_account_status",
            name="Check account status",
            description="Read-only: show whether an account is locked or disabled, its failed "
            "sign-ins and groups. Changes nothing, so it runs without approval.",
            risk_level="read_only",
            params_model=AccountParams,
            steps=(("Look up account", _find_account), ("Report status", _report_status)),
            check_targets=_check_account,
        ),
        WorkflowDef(
            key="unlock_account",
            name="Unlock account",
            description="Clear the lock and failed sign-in count on an enabled account.",
            risk_level="low",
            params_model=AccountParams,
            steps=(
                ("Look up account", _find_account),
                ("Check account is enabled", _require_enabled),
                ("Clear lock", _unlock),
                ("Verify account is unlocked", _verify_unlocked),
            ),
            check_targets=_check_account,
        ),
        WorkflowDef(
            key="reset_password",
            name="Force password reset",
            description="Expire the password so the user sets a new one at next sign-in, and "
            "sign out active sessions. No password is generated or shown to anyone.",
            risk_level="medium",
            params_model=AccountParams,
            steps=(
                ("Look up account", _find_account),
                ("Check account is enabled", _require_enabled),
                ("Expire password", _force_reset),
                ("Revoke active sessions", _revoke_sessions),
            ),
            check_targets=_check_account,
        ),
        WorkflowDef(
            key="add_to_group",
            name="Add user to group",
            description="Add an account to one of the allowlisted access groups.",
            risk_level="medium",
            params_model=GroupParams,
            steps=(
                ("Look up account", _find_account),
                ("Check current membership", _check_not_member),
                ("Add to group", _add_group),
                ("Verify membership", _verify_member),
            ),
            check_targets=_check_account,
        ),
        WorkflowDef(
            key="restart_service",
            name="Restart service",
            description="Stop and start one installed service on a host, then health-check it.",
            risk_level="medium",
            params_model=ServiceParams,
            steps=(
                ("Check host and service", _check_host),
                ("Stop service", _set_service("stopped")),
                ("Start service", _set_service("running")),
                ("Health check", _health_check),
            ),
            check_targets=_check_service,
        ),
        WorkflowDef(
            key="clear_print_queue",
            name="Clear print queue",
            description="Delete stuck jobs from a printer queue and reset the printer.",
            risk_level="low",
            params_model=PrinterParams,
            steps=(
                ("Check printer", _check_printer_step),
                ("Clear queue", _clear_queue),
                ("Verify queue is empty", _verify_printer),
            ),
            check_targets=_check_printer,
        ),
        WorkflowDef(
            key="disable_account",
            name="Disable account",
            description="Disable an account and sign out its sessions (for example a "
            "compromised account). High risk: needs an approver who can configure automation.",
            risk_level="high",
            params_model=DisableParams,
            steps=(
                ("Look up account", _find_account),
                ("Disable account", _disable),
                ("Revoke active sessions", _revoke_sessions),
                ("Verify account is disabled", _verify_disabled),
            ),
            check_targets=_check_account,
        ),
    )
}


def get(key: str) -> WorkflowDef:
    try:
        return WORKFLOWS[key]
    except KeyError:
        raise ValidationFailed(
            "Unknown workflow.", details=[{"field": "workflow_key", "issue": "not in catalogue"}]
        ) from None
