"""Runtime invariants that stay active under ``python -O`` (unlike ``assert``)."""

from __future__ import annotations


class InvariantError(RuntimeError):
    """A condition the code relies on did not hold; surfaces as a 500 with a safe message."""


def present[T](value: T | None, what: str) -> T:
    """Return ``value``, or raise if it is ``None``."""
    if value is None:
        raise InvariantError(f"{what} is missing")
    return value


def check(condition: object, what: str) -> None:
    """Raise unless ``condition`` is truthy."""
    if not condition:
        raise InvariantError(what)
