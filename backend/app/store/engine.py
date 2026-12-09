"""Console SQLite engine and idempotent DDL bootstrap (§5.2, §3).

The console database is SQLite in WAL mode with a single writer path.  The
canonical schema lives in ``ddl.sql``; :func:`init_console_store` executes it
idempotently on every boot (safe to run repeatedly and after a partial crash).
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.engine import Engine, make_url

from ..clock import utc_now_iso

SCHEMA_VERSION = 3
DDL_PATH = Path(__file__).with_name("ddl.sql")

_CREATE_RE = re.compile(
    r"^\s*CREATE\s+(?:UNIQUE\s+)?(TABLE|INDEX|TRIGGER)\s+"
    r"(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][A-Za-z0-9_]*)",
    re.IGNORECASE,
)
_LINE_COMMENT_RE = re.compile(r"--[^\n]*")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


@dataclass(frozen=True, slots=True)
class StoreHealth:
    ok: bool
    schema_version: int | None = None
    error: str | None = None


def create_console_engine(
    url: str,
    *,
    echo: bool = False,
    pool_size: int = 5,
) -> Engine:
    """Create the console engine, enforcing SQLite and applying PRAGMAs.

    The parent directory of a file-backed database is created if missing so a
    fresh ``/data`` volume boots without a separate init step.
    """
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite":
        raise ValueError(
            "The console database must be SQLite; multi-replica/MySQL consoles "
            "are explicitly out of scope (I11)"
        )

    database = parsed.database
    if database and database != ":memory:":
        Path(database).expanduser().parent.mkdir(parents=True, exist_ok=True)

    connect_args = {"check_same_thread": False, "timeout": 5.0}
    kwargs: dict[str, object] = {
        "echo": echo,
        "connect_args": connect_args,
        "pool_pre_ping": True,
    }
    if not database or database == ":memory:" or database == "":
        kwargs["poolclass"] = sa.pool.StaticPool
    else:
        kwargs["pool_size"] = pool_size
        kwargs["max_overflow"] = 0

    engine = sa.create_engine(parsed, **kwargs)
    event.listen(engine, "connect", _apply_sqlite_pragmas)
    return engine


def _apply_sqlite_pragmas(dbapi_connection: object, _connection_record: object) -> None:
    cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
    finally:
        cursor.close()


def split_sql_script(script: str) -> Iterator[str]:
    """Split a SQLite script, keeping ``CREATE TRIGGER ... BEGIN ... END`` whole."""
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            buffer = ""
            if statement:
                yield statement
    tail = buffer.strip()
    if tail:
        yield tail


def _strip_comments(statement: str) -> str:
    return _BLOCK_COMMENT_RE.sub("", _LINE_COMMENT_RE.sub("", statement)).strip()


def _is_effective(statement: str) -> bool:
    effective = _strip_comments(statement)
    if not effective:
        return False
    return not effective.upper().startswith("PRAGMA ")


def _existing_objects(conn: sa.Connection) -> set[tuple[str, str]]:
    rows = conn.exec_driver_sql("SELECT type, name FROM sqlite_master").all()
    return {(str(row[0]).lower(), str(row[1]).lower()) for row in rows}


def init_console_store(engine: Engine, ddl_path: Path | None = None) -> int:
    """Execute ``ddl.sql`` idempotently and record the schema version.

    PRAGMA statements in the script are skipped because they are already applied
    on every new DBAPI connection (and ``journal_mode=WAL`` cannot change inside
    a transaction).  Missing objects are created in one transaction.
    """
    path = ddl_path or DDL_PATH
    script = path.read_text(encoding="utf-8")

    with engine.begin() as conn:
        existing = _existing_objects(conn)
        for statement in split_sql_script(script):
            if not _is_effective(statement):
                continue
            match = _CREATE_RE.match(_strip_comments(statement))
            if match:
                kind = match.group(1).lower()
                name = match.group(2).lower()
                if (kind, name) in existing:
                    continue
            try:
                conn.exec_driver_sql(statement)
            except sa.exc.OperationalError as exc:  # defensive: concurrent init
                if "already exists" not in str(exc).lower():
                    raise

        conn.exec_driver_sql(
            "INSERT INTO schema_meta(key, value) VALUES('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(SCHEMA_VERSION),),
        )
        conn.exec_driver_sql(
            "INSERT OR IGNORE INTO schema_meta(key, value) VALUES('ddl_sha256', ?)",
            (hashlib.sha256(script.encode("utf-8")).hexdigest(),),
        )
        conn.exec_driver_sql(
            "INSERT OR IGNORE INTO schema_meta(key, value) VALUES('initialized_at', ?)",
            (utc_now_iso(),),
        )
    return SCHEMA_VERSION


def get_schema_version(engine: Engine) -> int | None:
    try:
        with engine.connect() as conn:
            row = conn.exec_driver_sql(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).first()
    except sa.exc.SQLAlchemyError:
        return None
    if row is None:
        return None
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return None


def check_store_health(engine: Engine) -> StoreHealth:
    """Readiness probe: console DB reachable and schema initialized."""
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
            row = conn.exec_driver_sql(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).first()
    except sa.exc.SQLAlchemyError as exc:
        return StoreHealth(ok=False, error=type(exc).__name__)
    if row is None:
        return StoreHealth(ok=False, error="schema_meta missing")
    try:
        version = int(row[0])
    except (TypeError, ValueError):
        return StoreHealth(ok=False, error="invalid schema_version")
    return StoreHealth(ok=version >= SCHEMA_VERSION, schema_version=version)


__all__ = [
    "DDL_PATH",
    "SCHEMA_VERSION",
    "StoreHealth",
    "check_store_health",
    "create_console_engine",
    "get_schema_version",
    "init_console_store",
    "split_sql_script",
]
