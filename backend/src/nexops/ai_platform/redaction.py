"""PII and secret redaction applied to every text sent to an external LLM provider.

Redaction is deliberately conservative: it replaces things that look like contact details,
network addresses, card numbers and credentials with typed placeholders. Ticket meaning is
kept ("cannot log in as [EMAIL]"), while personal data never leaves the platform.
"""

from __future__ import annotations

import re

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # key=value / key: value credentials ("password: hunter2", "api_key=abc")
    (
        re.compile(r"(?i)\b(pass(?:word|wd)?|pwd|secret|token|api[_-]?key)\b(\s*[:=]\s*)(\S+)"),
        r"\1\2[SECRET]",
    ),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[EMAIL]"),
    # 13-19 digit card-like numbers, optionally grouped
    (re.compile(r"\b(?:\d[ -]?){12,18}\d\b"), "[NUMBER]"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[IP]"),
]


# Phone numbers: +91 98765 43210, (555) 123-4567, 98765-43210, 9876543210. Digit groups are
# matched broadly, then only replaced when they hold 8-15 digits (so "Windows 11 23H2" stays).
_PHONE = re.compile(
    r"(?<!\w)(?<!\d\.)(?:\+\d{1,3}[ -]?)?(?:\(\d{2,4}\)[ -]?)?\d{2,5}(?:[ -]?\d{2,5}){0,3}"
    r"(?!\w|\.\d)"
)


def _phone(match: re.Match[str]) -> str:
    digits = sum(ch.isdigit() for ch in match.group(0))
    return "[PHONE]" if 8 <= digits <= 15 else match.group(0)


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return _PHONE.sub(_phone, text)
