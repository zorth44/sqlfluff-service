"""SELECT-only statement guard for the source engine (I1, §5.2).

Every statement that reaches a source DBAPI cursor passes through
``before_cursor_execute``.  After stripping leading whitespace and comments the
first token must be ``SELECT``, ``WITH`` or ``SHOW``; anything else raises
:class:`SourceWriteAttempt` before the driver sees it.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

ALLOWED_KEYWORDS: frozenset[str] = frozenset({"SELECT", "WITH", "SHOW"})
_SNIPPET_LIMIT = 120


class SourceWriteAttempt(Exception):
    """Raised when a non-read statement is aimed at the source database."""

    def __init__(self, statement: str, keyword: str | None = None) -> None:
        self.keyword = keyword
        self.statement_snippet = _snippet(statement)
        detail = f"keyword={keyword!r}" if keyword else "empty statement"
        super().__init__(f"source engine is SELECT-only ({detail})")


def _snippet(statement: str) -> str:
    collapsed = " ".join(str(statement).split())
    if len(collapsed) <= _SNIPPET_LIMIT:
        return collapsed
    return collapsed[: _SNIPPET_LIMIT - 3] + "..."


def _strip_leading_comments(statement: str) -> str:
    """Remove whitespace and leading SQL comments (MySQL and ANSI styles)."""
    text = statement.lstrip()
    while text:
        if text.startswith("--") or text.startswith("#"):
            newline = text.find("\n")
            if newline < 0:
                return ""
            text = text[newline + 1 :].lstrip()
            continue
        if text.startswith("/*"):
            end = text.find("*/")
            if end < 0:
                return ""
            text = text[end + 2 :].lstrip()
            continue
        break
    return text


def first_keyword(statement: str) -> str | None:
    """Return the upper-cased leading keyword after comments/whitespace."""
    text = _strip_leading_comments(str(statement))
    if not text:
        return None
    token = text.split(None, 1)[0]
    # ``(SELECT ...)`` is still a read, but the console never emits it; being
    # strict here keeps the guard trivially auditable.
    token = token.strip("();")
    return token.upper() if token else None


def is_read_statement(statement: str) -> bool:
    keyword = first_keyword(statement)
    return keyword in ALLOWED_KEYWORDS


def ensure_select_only(statement: str) -> None:
    """Raise :class:`SourceWriteAttempt` unless the statement is a read."""
    keyword = first_keyword(statement)
    if keyword not in ALLOWED_KEYWORDS:
        raise SourceWriteAttempt(str(statement), keyword)


def _guarded_execute(
    _conn: Any,
    _cursor: Any,
    statement: str,
    _parameters: Any,
    _context: Any,
    _executemany: bool,
) -> None:
    keyword = first_keyword(statement)
    if keyword in ALLOWED_KEYWORDS:
        return
    attempt = SourceWriteAttempt(str(statement), keyword)
    # Never log bound parameters: they may carry sensitive values (I10).
    logger.warning(
        "source_write_attempt_blocked",
        extra={"keyword": keyword, "statement": attempt.statement_snippet},
    )
    raise attempt


def install_select_only_guard(engine: Engine) -> None:
    """Attach the guard to every DBAPI cursor checkout on ``engine``."""
    event.listen(engine, "before_cursor_execute", _guarded_execute)


__all__ = [
    "ALLOWED_KEYWORDS",
    "SourceWriteAttempt",
    "ensure_select_only",
    "first_keyword",
    "install_select_only_guard",
    "is_read_statement",
]
