"""Full-text helpers for PostgreSQL ``tsquery``.

User text never goes through ``to_tsquery`` (whose syntax a stray character can break); words are
extracted here and passed to ``websearch_to_tsquery``, which accepts any input without errors.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func

_WORD = re.compile(r"\w+", re.UNICODE)
MAX_WORDS = 64


def any_word_query(text: str) -> Any:
    """A tsquery that matches documents containing ANY of the words in ``text`` (OR search)."""
    seen: dict[str, None] = {}
    for word in _WORD.findall(text.lower()):
        if len(word) > 1 and word != "or":
            seen.setdefault(word[:60], None)
        if len(seen) >= MAX_WORDS:
            break
    return func.websearch_to_tsquery("english", " or ".join(seen))
