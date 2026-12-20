"""Create or update the Owner account (the company owner, full access).

    python -m nexops.owner                       # asks for email, name and password
    OWNER_EMAIL=... OWNER_PASSWORD=... python -m nexops.owner   # non-interactive
    python -m nexops.owner --if-missing          # cloud start-up: create once, never reset

Nothing here is stored in the repository: the email and password come from the prompt or from
environment variables (for example a local, git-ignored ``.env``). The password is hashed with
Argon2id like every other account and must pass the normal password policy.
Running it again for the same email resets that account's password and makes sure it has the
Owner role, so it doubles as a "forgot the owner password" recovery tool for local setups.
"""

from __future__ import annotations

import getpass
import os
import sys
import uuid
from dataclasses import dataclass

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nexops.core.config import Settings, get_settings
from nexops.core.security import hash_password, password_problems
from nexops.db.session import get_sessionmaker
from nexops.modules.audit.application import service as audit
from nexops.modules.identity.domain.constants import BuiltInRole
from nexops.modules.identity.infrastructure.models import Department, Role, User
from nexops.seed import seed_reference


class OwnerSetupError(ValueError):
    """Input rejected (bad email, weak password)."""


@dataclass
class OwnerResult:
    user_id: uuid.UUID
    created: bool


def ensure_owner(
    db: Session, settings: Settings, *, email: str, full_name: str, password: str
) -> OwnerResult:
    try:
        email = validate_email(email.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise OwnerSetupError(f"Email rejected: {exc}") from exc
    full_name = full_name.strip() or email.split("@")[0]
    if problems := password_problems(password, email=email, name=full_name):
        raise OwnerSetupError("Password rejected: " + " ".join(problems))

    tenant = seed_reference(db, settings)  # permissions and the Owner role must exist first
    owner_role = db.scalar(
        select(Role).where(Role.tenant_id == tenant.id, Role.key == BuiltInRole.OWNER.value)
    )
    if owner_role is None:  # pragma: no cover - seed_reference always creates it
        raise OwnerSetupError("Owner role is missing; run python -m nexops.seed first.")
    it_dept = db.scalar(
        select(Department).where(Department.tenant_id == tenant.id, Department.name == "IT")
    )
    user = db.scalar(
        select(User).where(User.tenant_id == tenant.id, func.lower(User.email) == email)
    )
    created = user is None
    if user is None:
        user = User(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            email=email,
            full_name=full_name,
            status="active",
            department_id=it_dept.id if it_dept else None,
            job_title="Owner",
            roles=[],
        )
        db.add(user)
    user.full_name = full_name
    user.password_hash = hash_password(password)
    user.status = "active"
    user.failed_login_count = 0
    user.locked_until = None
    if owner_role not in user.roles:
        user.roles = [*user.roles, owner_role]
    db.flush()
    audit.record(
        db,
        tenant_id=tenant.id,
        actor_type="system",
        action="owner.created" if created else "owner.updated",
        entity_type="user",
        entity_id=user.id,
        after={"roles": sorted(r.key for r in user.roles)},
    )
    db.commit()
    return OwnerResult(user_id=user.id, created=created)


def _ask(prompt: str, env: str) -> str:
    value = os.environ.get(env, "").strip()
    return value or input(prompt).strip()


def owner_exists(db: Session, settings: Settings, email: str) -> bool:
    tenant = seed_reference(db, settings)
    return (
        db.scalar(
            select(User.id).where(
                User.tenant_id == tenant.id, func.lower(User.email) == email.strip().lower()
            )
        )
        is not None
    )


def _create_if_missing() -> None:
    """Start-up hook for hosts without a shell: create the Owner once from OWNER_* variables.

    Does nothing when OWNER_EMAIL or OWNER_PASSWORD is not set, or when that account already
    exists, so a password changed in the app is never reset by a restart.
    """
    email = os.environ.get("OWNER_EMAIL", "").strip()
    password = os.environ.get("OWNER_PASSWORD") or ""
    if not email or not password:
        print("Owner setup skipped (OWNER_EMAIL / OWNER_PASSWORD not set).")
        return
    settings = get_settings()
    with get_sessionmaker()() as db:
        if owner_exists(db, settings, email):
            print("Owner account already exists; nothing changed.")
            return
        try:
            ensure_owner(
                db,
                settings,
                email=email,
                full_name=os.environ.get("OWNER_NAME", ""),
                password=password,
            )
        except OwnerSetupError as exc:
            sys.exit(f"{exc} The Owner account was not created.")
    print("Owner account created. You can now remove OWNER_PASSWORD from the host settings.")


def main() -> None:  # pragma: no cover - interactive CLI wrapper
    if "--if-missing" in sys.argv[1:]:
        _create_if_missing()
        return
    print("NexOps AI - create or update the Owner account (full access).")
    email = _ask("Owner email: ", "OWNER_EMAIL")
    name = _ask("Owner full name: ", "OWNER_NAME")
    password = os.environ.get("OWNER_PASSWORD") or ""
    if not password:
        password = getpass.getpass("Owner password (min 12 characters, hidden): ")
        if password != getpass.getpass("Type the password again: "):
            sys.exit("Passwords do not match. Nothing was changed.")
    with get_sessionmaker()() as db:
        try:
            result = ensure_owner(
                db, get_settings(), email=email, full_name=name, password=password
            )
        except OwnerSetupError as exc:
            sys.exit(f"{exc} Nothing was changed.")
    verb = "created" if result.created else "updated (password reset, Owner role ensured)"
    print(f"Owner account {verb}. Sign in at http://127.0.0.1:5173 with that email.")


if __name__ == "__main__":  # pragma: no cover
    main()
