"""MySQL/SQLite dialect handling for the read-only source engine (§5.2).

Responsibilities:

* session initialisation — ``SET SESSION TRANSACTION READ ONLY`` +
  ``SET SESSION max_execution_time`` for MySQL, ``PRAGMA query_only=ON`` +
  ``busy_timeout`` for SQLite;
* the source clock probe and session/global time-zone detection;
* the per-statement ``MAX_EXECUTION_TIME`` hint (MySQL only).

The clock statement deliberately lives here rather than in ``queries.py``: the
``NOW()``/``CURRENT_TIMESTAMP`` surface is the single documented exception to
"all source SQL in queries.py", because the banned-construct scan (§5.8) must
keep queries.py free of temporal SQL functions.

The session time zone is intentionally **not** set: hiding a mismatch would
defeat the clock-skew report (§1.4, §5.2).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine, make_url

from ..clock import SourceClock, parse_ts, utc_now

logger = logging.getLogger(__name__)

DIALECT_MYSQL = "mysql"
DIALECT_SQLITE = "sqlite"
DIALECT_NONE = "none"

_MYSQL_BACKENDS = frozenset({"mysql", "mariadb"})


class SourceClockError(Exception):
    """The source clock probe returned an unparseable value."""


def dialect_name(url_or_engine: str | Engine) -> str:
    """Return ``mysql`` / ``sqlite`` / ``none`` for a URL or engine."""
    if isinstance(url_or_engine, Engine):
        name = url_or_engine.dialect.name.lower()
    else:
        raw = url_or_engine.strip()
        if not raw:
            return DIALECT_NONE
        name = make_url(raw).get_backend_name().lower()
    if name in _MYSQL_BACKENDS:
        return DIALECT_MYSQL
    if name == DIALECT_SQLITE:
        return DIALECT_SQLITE
    return name


def configure_dbapi_connection(
    dbapi_connection: Any,
    dialect: str,
    *,
    max_execution_ms: int,
) -> None:
    """Apply read-only session settings on a fresh DBAPI connection."""
    cursor = dbapi_connection.cursor()
    try:
        if dialect == DIALECT_MYSQL:
            cursor.execute("SET SESSION TRANSACTION READ ONLY")
            cursor.execute(f"SET SESSION max_execution_time = {int(max_execution_ms)}")
        elif dialect == DIALECT_SQLITE:
            cursor.execute("PRAGMA query_only=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
    finally:
        cursor.close()


def install_session_init(engine: Engine, dialect: str, *, max_execution_ms: int) -> None:
    """Register the connect-time session initialiser on ``engine``."""
    from sqlalchemy import event

    def _on_connect(dbapi_connection: Any, _connection_record: Any) -> None:
        configure_dbapi_connection(
            dbapi_connection, dialect, max_execution_ms=max_execution_ms
        )

    event.listen(engine, "connect", _on_connect)


def apply_statement_hint(
    statement: sa.Select[Any], dialect: str, *, max_execution_ms: int
) -> sa.Select[Any]:
    """Inject the MySQL execution-time hint; SQLite ignores it."""
    if dialect == DIALECT_MYSQL and max_execution_ms > 0:
        return statement.prefix_with(f"/*+ MAX_EXECUTION_TIME({int(max_execution_ms)}) */")
    return statement


def clock_statement(dialect: str) -> sa.Select[Any]:
    """Source-clock probe.

    MySQL returns session-time wall time, UTC time and both time zones.  SQLite
    has a single UTC clock, so both values are the same.
    """
    if dialect == DIALECT_SQLITE:
        now_value = sa.func.datetime(sa.literal("now"))
        return sa.select(
            now_value.label("db_now"),
            now_value.label("db_utc_now"),
            sa.literal("UTC").label("session_tz"),
            sa.literal("UTC").label("global_tz"),
        )
    if dialect == DIALECT_MYSQL:
        return sa.select(
            sa.literal_column("CURRENT_TIMESTAMP(6)").label("db_now"),
            sa.literal_column("UTC_TIMESTAMP(6)").label("db_utc_now"),
            sa.literal_column("@@session.time_zone").label("session_tz"),
            sa.literal_column("@@global.time_zone").label("global_tz"),
        )
    raise ValueError(f"unsupported source dialect: {dialect!r}")


def _coerce_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    parsed = parse_ts(value if isinstance(value, str) else str(value))
    if parsed is None:
        raise SourceClockError("source clock probe returned an empty datetime")
    return parsed


def clock_from_row(row: dict[str, Any], *, fetched_at: datetime | None = None) -> SourceClock:
    """Build a :class:`SourceClock` from a ``clock_statement`` row."""
    try:
        db_now = _coerce_datetime(row.get("db_now"))
        db_utc_raw = row.get("db_utc_now")
        db_utc_now = _coerce_datetime(db_utc_raw) if db_utc_raw is not None else None
    except SourceClockError:
        raise
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive
        raise SourceClockError(str(exc)) from exc
    session_tz = row.get("session_tz")
    global_tz = row.get("global_tz")
    return SourceClock(
        db_now=db_now,
        db_utc_now=db_utc_now,
        session_tz=str(session_tz) if session_tz is not None else None,
        global_tz=str(global_tz) if global_tz is not None else None,
        fetched_at=fetched_at or utc_now(),
    )


def mysql_connect_args(
    *,
    statement_timeout_s: int,
    connect_timeout_s: int = 5,
    write_timeout_s: int = 5,
) -> dict[str, Any]:
    """PyMySQL connect arguments (§5.2)."""
    return {
        "connect_timeout": int(connect_timeout_s),
        "read_timeout": int(statement_timeout_s) + 2,
        "write_timeout": int(write_timeout_s),
        "charset": "utf8mb4",
    }


def sqlite_connect_args() -> dict[str, Any]:
    return {"check_same_thread": False, "timeout": 5.0}


__all__ = [
    "DIALECT_MYSQL",
    "DIALECT_NONE",
    "DIALECT_SQLITE",
    "SourceClockError",
    "apply_statement_hint",
    "clock_from_row",
    "clock_statement",
    "configure_dbapi_connection",
    "dialect_name",
    "install_session_init",
    "mysql_connect_args",
    "sqlite_connect_args",
]
