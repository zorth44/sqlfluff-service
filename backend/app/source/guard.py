"""SELECT-only statement guard for the source engine (I1, §5.2).

Every statement that reaches a source DBAPI cursor passes through
``before_cursor_execute``.  After stripping leading whitespace and comments the
first token must be ``SELECT``, ``WITH``, ``SHOW`` or ``EXPLAIN``; anything else
raises :class:`SourceWriteAttempt` before the driver sees it.

The console's read-only SQL workbench uses :func:`ensure_single_read_statement`
for a second, stricter layer: comments and string literals are removed before
the statement is checked for a single terminator and for any DDL/DML keyword.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

ALLOWED_KEYWORDS: frozenset[str] = frozenset({"SELECT", "WITH", "SHOW", "EXPLAIN"})
FORBIDDEN_KEYWORDS: frozenset[str] = frozenset(
    {
        "ATTACH",
        "ALTER",
        "ANALYZE",
        "BEGIN",
        "CALL",
        "COMMIT",
        "CREATE",
        "DEALLOCATE",
        "DELETE",
        "DETACH",
        "DO",
        "DROP",
        "DUMPFILE",
        "EXEC",
        "EXECUTE",
        "FLUSH",
        "GRANT",
        "HANDLER",
        "INSERT",
        "INTO",
        "KILL",
        "LOAD",
        "LOCK",
        "MERGE",
        "OPTIMIZE",
        "OUTFILE",
        "PRAGMA",
        "PREPARE",
        "REINDEX",
        "RELEASE",
        "REPAIR",
        "REPLACE",
        "REVOKE",
        "ROLLBACK",
        "SAVEPOINT",
        "SET",
        "SHUTDOWN",
        "TRUNCATE",
        "UNLOCK",
        "UPDATE",
        "UPSERT",
        "USE",
        "VACUUM",
    }
)

_SNIPPET_LIMIT = 120
_MAX_STATEMENT_CHARS = 100_000
_STRING_LITERAL_RE = re.compile(
    r"'(?:\\.|''|[^'\\])*'"
    r'|"(?:\\.|""|[^"\\])*"'
    r"|`(?:``|[^`])*`"
    r"|\[[^\]]*\]",
    re.DOTALL,
)
_COMMENT_RE = re.compile(r"/\*.*?\*/|(?:--|#)[^\n]*", re.DOTALL)
_FORBIDDEN_RE = re.compile(
    r"\b(" + "|".join(sorted(FORBIDDEN_KEYWORDS)) + r")\b", re.IGNORECASE
)
_MULTI_STATEMENT_RE = re.compile(r";\s*\S")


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


def _mask_literals(statement: str) -> str:
    """Replace string literals/quoted identifiers with a single space."""
    return _STRING_LITERAL_RE.sub(" ", statement)


def strip_sql_comments(statement: str) -> str:
    """Remove block/line comments (never used for execution)."""
    return _COMMENT_RE.sub(" ", statement)


def ensure_single_read_statement(statement: str) -> str:
    """Validate one read-only statement and return it unchanged.

    Rejects empty input, oversized input, MySQL executable comments, multiple
    statements and any DDL/DML keyword outside string literals.  Execution is
    still protected by the engine-level SELECT-only guard and a read-only DB
    session; this layer exists to give the API a precise validation error.
    """
    text = str(statement or "")
    if not text.strip():
        raise SourceWriteAttempt(text, None)
    if len(text) > _MAX_STATEMENT_CHARS:
        raise SourceWriteAttempt(text, "STATEMENT_TOO_LONG")
    if "\x00" in text:
        raise SourceWriteAttempt(text, "NUL_BYTE")
    if "/*!" in text:
        # MySQL executable comments must never reach the server (they can run
        # arbitrary tokens that the surrounding text does not reveal).
        raise SourceWriteAttempt(text, "EXECUTABLE_COMMENT")

    code = strip_sql_comments(_mask_literals(text)).strip()
    keyword = first_keyword(code)
    if keyword not in ALLOWED_KEYWORDS:
        raise SourceWriteAttempt(text, keyword)

    body = code
    while body.endswith(";"):
        body = body[:-1].rstrip()
    if _MULTI_STATEMENT_RE.search(body):
        raise SourceWriteAttempt(text, "MULTI_STATEMENT")

    match = _FORBIDDEN_RE.search(body)
    if match is not None:
        raise SourceWriteAttempt(text, match.group(1).upper())
    return text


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
    "FORBIDDEN_KEYWORDS",
    "SourceWriteAttempt",
    "ensure_select_only",
    "ensure_single_read_statement",
    "first_keyword",
    "install_select_only_guard",
    "is_read_statement",
    "strip_sql_comments",
]
