"""Source engine builder (§5.2).

Production source is MySQL (read-only account + read-only session + cursor
guard).  Demo mode points the same code path at SQLite with ``PRAGMA
query_only=ON``.  Engine creation never connects eagerly, so a broken or
unreachable source cannot stop the console from booting (I8); callers probe and
serve degraded instead.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine, make_url

from ..config import Settings
from ..logging import redact
from .dialect import (
    DIALECT_MYSQL,
    DIALECT_NONE,
    DIALECT_SQLITE,
    dialect_name,
    install_session_init,
    mysql_connect_args,
    sqlite_connect_args,
)
from .guard import install_select_only_guard

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SourceEngineInfo:
    """Result of a best-effort engine build + probe."""

    engine: Engine | None
    dialect: str
    url_present: bool
    available: bool
    error: str | None = None

    @property
    def configured(self) -> bool:
        return self.engine is not None


def create_source_engine(
    url: str,
    settings: Settings,
    *,
    echo: bool = False,
) -> Engine:
    """Create the read-only source engine.  Does not open a connection."""
    parsed = make_url(url)
    dialect = dialect_name(url)
    if dialect == DIALECT_SQLITE:
        database = parsed.database
        if database and database != ":memory:":
            Path(database).expanduser().parent.mkdir(parents=True, exist_ok=True)
        kwargs: dict[str, Any] = {
            "echo": echo,
            "connect_args": sqlite_connect_args(),
            "pool_pre_ping": True,
        }
        if not database or database in {":memory:", ""}:
            kwargs["poolclass"] = sa.pool.StaticPool
        else:
            kwargs["pool_size"] = max(1, settings.source_pool_size)
            kwargs["max_overflow"] = 0
            kwargs["pool_timeout"] = 2
    elif dialect == DIALECT_MYSQL:
        kwargs = {
            "echo": echo,
            "connect_args": mysql_connect_args(
                statement_timeout_s=settings.source_statement_timeout_s
            ),
            "pool_size": max(1, settings.source_pool_size),
            "max_overflow": 0,
            "pool_timeout": 2,
            "pool_pre_ping": True,
            "pool_recycle": 300,
            # Read-only autocommit transactions keep the service's row locks
            # and history list untouched.
            "isolation_level": "AUTOCOMMIT",
        }
    else:
        raise ValueError(f"unsupported source backend: {parsed.get_backend_name()!r}")

    engine = sa.create_engine(parsed, **kwargs)
    install_session_init(
        engine, dialect, max_execution_ms=settings.source_max_execution_ms
    )
    install_select_only_guard(engine)
    return engine


def probe_source(engine: Engine) -> tuple[bool, str | None]:
    """``SELECT 1`` connectivity probe; never leaks DSNs or credentials."""
    try:
        with engine.connect() as conn:
            conn.execute(sa.select(sa.literal(1))).first()
    except Exception as exc:
        message = redact(f"{type(exc).__name__}: {exc}")
        logger.warning("source_probe_failed", extra={"error": message})
        return False, message
    return True, None


def create_source_engine_gracefully(settings: Settings) -> SourceEngineInfo:
    """Build + probe the source engine, degrading to ``available=False``."""
    url = settings.resolved_service_database_url
    if not url:
        logger.info("source_not_configured")
        return SourceEngineInfo(
            engine=None,
            dialect=DIALECT_NONE,
            url_present=False,
            available=False,
            error="source database is not configured",
        )
    return create_source_engine_from_url_gracefully(url, settings)


def create_source_engine_from_url_gracefully(
    url: str, settings: Settings
) -> SourceEngineInfo:
    """Build + probe an explicit source URL (datasource hot-swap/bootstrap)."""
    try:
        engine = create_source_engine(url, settings)
    except Exception as exc:
        message = redact(f"{type(exc).__name__}: {exc}")
        logger.error("source_engine_build_failed", extra={"error": message})
        return SourceEngineInfo(
            engine=None,
            dialect=_safe_dialect(url),
            url_present=True,
            available=False,
            error=message,
        )
    available, error = probe_source(engine)
    return SourceEngineInfo(
        engine=engine,
        dialect=dialect_name(engine),
        url_present=True,
        available=available,
        error=error,
    )


def _safe_dialect(url: str) -> str:
    try:
        return dialect_name(url)
    except Exception:  # pragma: no cover - malformed URL
        return DIALECT_NONE


def dispose_source_engine(engine: Engine | None) -> None:
    if engine is not None:
        engine.dispose()


def create_writable_sqlite_engine(url: str, *, echo: bool = False) -> Engine:
    """Writable engine for demo fixtures only (never used for production)."""
    parsed = make_url(url)
    if parsed.get_backend_name() != DIALECT_SQLITE:
        raise ValueError("demo fixtures require a SQLite service database")
    database = parsed.database
    if database and database != ":memory:":
        Path(database).expanduser().parent.mkdir(parents=True, exist_ok=True)
    kwargs: dict[str, Any] = {
        "echo": echo,
        "connect_args": sqlite_connect_args(),
        "pool_pre_ping": True,
    }
    if not database or database in {":memory:", ""}:
        kwargs["poolclass"] = sa.pool.StaticPool
    else:
        kwargs["pool_size"] = 2
        kwargs["max_overflow"] = 2
    engine = sa.create_engine(parsed, **kwargs)

    from sqlalchemy import event

    def _pragmas(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
        finally:
            cursor.close()

    event.listen(engine, "connect", _pragmas)
    return engine


__all__ = [
    "SourceEngineInfo",
    "create_source_engine",
    "create_source_engine_from_url_gracefully",
    "create_source_engine_gracefully",
    "create_writable_sqlite_engine",
    "dispose_source_engine",
    "probe_source",
]
