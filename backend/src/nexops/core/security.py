"""Password hashing, opaque tokens and JWT access tokens.

- Passwords: Argon2id (argon2-cffi defaults follow RFC 9106 low-memory profile).
- Opaque tokens (refresh, invitation, reset): 32 random bytes, only their SHA-256 is stored.
- Access tokens: short-lived HS256 JWTs bound to a session, so logout revokes them at once.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from nexops.core.config import Settings

_hasher = PasswordHasher()
# Verifying against a dummy hash for unknown emails keeps login timing uniform.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))

_COMMON_PASSWORDS_FILE = Path(__file__).with_name("common_passwords.txt")
_common_passwords: frozenset[str] | None = None


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def _load_common() -> frozenset[str]:
    global _common_passwords
    if _common_passwords is None:
        lines = _COMMON_PASSWORDS_FILE.read_text(encoding="utf-8").splitlines()
        _common_passwords = frozenset(
            x.strip().lower() for x in lines if x.strip() and not x.startswith("#")
        )
    return _common_passwords


def password_problems(
    password: str, *, email: str | None = None, name: str | None = None
) -> list[str]:
    """Return reasons a new password is unacceptable (empty list = acceptable)."""
    problems: list[str] = []
    if len(password) < 12:
        problems.append("Use at least 12 characters.")
    if len(password) > 128:
        problems.append("Use at most 128 characters.")
    lowered = password.lower()
    if lowered in _load_common() or len(set(password)) < 5:
        problems.append("This password is too common or too simple.")
    for value in (email.split("@")[0] if email else None, name):
        if value and len(value) >= 4 and value.lower() in lowered:
            problems.append("Do not include your name or email in the password.")
            break
    return problems


def new_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def csrf_token_for(family_id: uuid.UUID, settings: Settings) -> str:
    """CSRF token bound to a session family (sent back as X-CSRF-Token on refresh)."""
    key = settings.jwt_secret.get_secret_value().encode("utf-8")
    return hmac.new(key, b"csrf:" + family_id.bytes, hashlib.sha256).hexdigest()


def csrf_matches(token: str | None, family_id: uuid.UUID, settings: Settings) -> bool:
    return bool(token) and hmac.compare_digest(token or "", csrf_token_for(family_id, settings))


@dataclass(frozen=True)
class AccessClaims:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    session_id: uuid.UUID


def create_access_token(claims: AccessClaims, settings: Settings) -> tuple[str, int]:
    now = datetime.now(UTC)
    ttl = timedelta(minutes=settings.access_token_minutes)
    payload = {
        "sub": str(claims.user_id),
        "tid": str(claims.tenant_id),
        "sid": str(claims.session_id),
        "iss": settings.jwt_issuer,
        "typ": "access",
        "iat": now,
        "exp": now + ttl,
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm="HS256")
    return token, int(ttl.total_seconds())


def decode_access_token(token: str, settings: Settings) -> AccessClaims | None:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "tid", "sid", "iss"]},
        )
        if payload.get("typ") != "access":
            return None
        return AccessClaims(
            user_id=uuid.UUID(payload["sub"]),
            tenant_id=uuid.UUID(payload["tid"]),
            session_id=uuid.UUID(payload["sid"]),
        )
    except (jwt.PyJWTError, ValueError, KeyError):
        return None
