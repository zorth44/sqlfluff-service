"""Dynamic source datasource management: URL building, live tests and hot swap.

The datasource registry lives in the console SQLite database; this service is
the only place that turns a datasource row into a SQLAlchemy URL or ``Engine``.
Passwords are used to build DSNs but are never returned, logged or persisted in
audit payloads.  Every source engine created here keeps the console's
read-only guarantees (SELECT-only cursor guard + read-only DB session).

Hot swapping is serialized against the poller tick so a new source is never
observed halfway through a refresh, and stale T1/T2 rows are cleared whenever
the active source identity changes.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import quote_plus

import sqlalchemy as sa
from sqlalchemy.engine import Engine, make_url

from ..config import Settings
from ..errors import ErrorCode, OpsError
from ..logging import redact
from ..source.dialect import DIALECT_MYSQL, DIALECT_NONE, DIALECT_SQLITE, dialect_name
from ..source.engine import create_source_engine, probe_source
from ..source.repo import SourceRepo
from ..store.models import (
    agg_daily_dim,
    agg_daily_rules,
    agg_daily_totals,
    agg_sla_daily,
    read_model_job_rules,
    read_model_jobs,
    read_model_tasks,
    sync_state,
    worker_attribution,
    worker_snapshots,
)
from ..store.repos import Repos
from .poller import TICK_BUSY

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..api.deps import AppContainer

logger = logging.getLogger(__name__)

SOURCE_TABLES: tuple[str, ...] = (
    "linting_jobs",
    "linting_tasks",
    "linting_violations",
    "rule_definitions",
    "worker_registry",
)
ENV_DATASOURCE_NAME = "环境默认数据源"
SOURCE_FINGERPRINT_KEY = "source_fingerprint"
_FIELD_NAMES = (
    "db_type",
    "host",
    "port",
    "username",
    "password",
    "database_name",
    "raw_url",
)
_MYSQL_BACKENDS = frozenset({"mysql", "mariadb"})


@dataclass(frozen=True, slots=True)
class SourceRuntime:
    """Result of building an engine + repo for a datasource URL."""

    engine: Engine | None
    source: SourceRepo | None
    available: bool
    error: str | None
    dialect: str


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _scrub(text: str, *secrets: Any) -> str:
    scrubbed = text
    for secret in secrets:
        if secret is None:
            continue
        value = str(secret)
        if value:
            scrubbed = scrubbed.replace(value, "[REDACTED]")
    return redact(scrubbed)


def _url_host(host: str) -> str:
    if ":" in host and not host.startswith("["):
        return f"[{host}]"
    return host


def _append_mysql_charset(url: str) -> str:
    try:
        backend = make_url(url).get_backend_name().lower()
    except Exception:
        return url
    if backend not in _MYSQL_BACKENDS or "charset=" in url:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}charset=utf8mb4"


def build_datasource_url(row: Mapping[str, Any]) -> str:
    """Build a safe, driver-explicit SQLAlchemy URL from a datasource row.

    ``raw_url`` wins over structured fields.  MySQL URLs are normalized to
    ``mysql+pymysql`` with ``charset=utf8mb4``; credentials are ``quote_plus``
    encoded so passwords such as ``Boc@2023!!`` work verbatim.
    """
    raw_url = _text(row.get("raw_url"))
    if raw_url:
        url = raw_url
        lowered = url.lower()
        if lowered.startswith("mysql://"):
            url = f"mysql+pymysql://{url[len('mysql://') :]}"
        elif lowered.startswith("mariadb://"):
            url = f"mysql+pymysql://{url[len('mariadb://') :]}"
        url = _append_mysql_charset(url)
        _validate_url(url)
        return url

    db_type = (_text(row.get("db_type")) or DIALECT_MYSQL).lower()
    if db_type in _MYSQL_BACKENDS:
        host = _text(row.get("host"))
        database_name = _text(row.get("database_name"))
        if not host or not database_name:
            raise ValueError("MySQL 数据源需要 host 与 database_name")
        try:
            port = int(row.get("port") or 3306)
        except (TypeError, ValueError) as exc:
            raise ValueError("数据源端口无效") from exc
        if not 1 <= port <= 65535:
            raise ValueError("数据源端口必须在 1..65535 之间")
        username = _text(row.get("username")) or ""
        password = row.get("password")
        password_text = "" if password is None else str(password)
        credentials = ""
        if username or password_text:
            credentials = quote_plus(username)
            if password_text:
                credentials = f"{credentials}:{quote_plus(password_text)}"
            credentials = f"{credentials}@"
        url = (
            f"mysql+pymysql://{credentials}{_url_host(host)}:{port}/"
            f"{quote_plus(database_name)}?charset=utf8mb4"
        )
        _validate_url(url)
        return url

    if db_type == DIALECT_SQLITE:
        database_name = _text(row.get("database_name")) or _text(row.get("host"))
        if not database_name:
            raise ValueError("SQLite 数据源需要 database_name 或 raw_url")
        url = f"sqlite:///{database_name}"
        _validate_url(url)
        return url

    raise ValueError(f"不支持的数据源类型: {db_type}")


def _validate_url(url: str) -> None:
    try:
        make_url(url)
    except Exception as exc:
        raise ValueError(f"数据源 URL 无效（{type(exc).__name__}）") from exc


def dialect_hint(row: Mapping[str, Any]) -> str:
    db_type = (_text(row.get("db_type")) or "").lower()
    if db_type in _MYSQL_BACKENDS:
        return DIALECT_MYSQL
    if db_type == DIALECT_SQLITE:
        return DIALECT_SQLITE
    raw_url = _text(row.get("raw_url"))
    if raw_url:
        try:
            return dialect_name(raw_url)
        except Exception:
            return DIALECT_NONE
    return DIALECT_NONE


def masked_datasource_url(row: Mapping[str, Any]) -> str | None:
    """Human-readable URL with the password replaced by ``***``."""
    try:
        url = build_datasource_url(row)
        return make_url(url).render_as_string(hide_password=True)
    except Exception:
        return None


def datasource_public(row: Mapping[str, Any]) -> dict[str, Any]:
    """API-safe datasource view (never includes the password or raw URL)."""
    datasource_id = row.get("id")
    port = row.get("port")
    return {
        "id": int(datasource_id) if datasource_id is not None else 0,
        "name": str(row.get("name") or ""),
        "db_type": str(row.get("db_type") or DIALECT_MYSQL),
        "host": row.get("host"),
        "port": int(port) if port is not None else None,
        "username": row.get("username"),
        "database_name": row.get("database_name"),
        "has_password": bool(row.get("password")),
        "uses_raw_url": bool(row.get("raw_url")),
        "masked_url": masked_datasource_url(row),
        "is_active": bool(int(row.get("is_active") or 0)),
        "last_status": row.get("last_status"),
        "last_error": row.get("last_error"),
        "last_tested_at": row.get("last_tested_at"),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def source_fingerprint(row: Mapping[str, Any]) -> str:
    """Stable identity of a connection (excluding the password)."""
    url = build_datasource_url(row)
    safe = make_url(url).render_as_string(hide_password=True)
    return hashlib.sha256(safe.encode("utf-8")).hexdigest()


def _derived_tables() -> tuple[sa.Table, ...]:
    """T1/T2/sync tables in child-before-parent delete order."""
    return (
        read_model_job_rules,
        read_model_tasks,
        read_model_jobs,
        worker_attribution,
        worker_snapshots,
        agg_daily_rules,
        agg_daily_dim,
        agg_daily_totals,
        agg_sla_daily,
        sync_state,
    )


def clear_derived_data(engine: Engine) -> dict[str, int]:
    """Delete all T1/T2/sync rows so a new datasource never mixes with old."""
    cleared: dict[str, int] = {}
    with engine.begin() as conn:
        for table in _derived_tables():
            result = conn.execute(sa.delete(table))
            cleared[table.name] = int(result.rowcount or 0)
    return cleared


def has_read_model_data(engine: Engine) -> bool:
    try:
        with engine.connect() as conn:
            return conn.exec_driver_sql("SELECT 1 FROM read_model_jobs LIMIT 1").first() is not None
    except sa.exc.SQLAlchemyError:
        return False


def _table_exists(conn: sa.Connection, dialect: str, table: str) -> bool:
    if dialect == DIALECT_MYSQL:
        statement = sa.text(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = DATABASE() AND table_name = :name"
        )
    elif dialect == DIALECT_SQLITE:
        statement = sa.text(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = :name"
        )
    else:  # pragma: no cover - only MySQL/SQLite are supported
        return False
    value = conn.execute(statement, {"name": table}).scalar_one()
    return int(value) > 0


def _server_version(conn: sa.Connection, dialect: str) -> str | None:
    if dialect == DIALECT_MYSQL:
        row = conn.exec_driver_sql("SELECT VERSION()").first()
    elif dialect == DIALECT_SQLITE:
        row = conn.exec_driver_sql("SELECT sqlite_version()").first()
    else:  # pragma: no cover - only MySQL/SQLite are supported
        return None
    return str(row[0]) if row is not None and row[0] is not None else None


class DatasourceService:
    def __init__(self, settings: Settings, repos: Repos) -> None:
        self._settings = settings
        self._repos = repos
        self._reload_lock = threading.Lock()
        self._refresh_tasks: set[asyncio.Task[Any]] = set()

    # --- connection testing ----------------------------------------------
    async def test_connection(
        self, payload_or_id: int | Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        row, spec, datasource_id = self._resolve_test_spec(payload_or_id)
        result = await asyncio.to_thread(self._test_connection_sync, spec)
        result["datasource_id"] = datasource_id
        if datasource_id is not None:
            status = "ok" if result.get("ok") else "error"
            error = result.get("error")
            self._repos.datasources.record_test_result(
                datasource_id,
                status=status,
                error=str(error) if error else None,
            )
        return result

    def _resolve_test_spec(
        self, payload_or_id: int | Mapping[str, Any] | None
    ) -> tuple[dict[str, Any] | None, dict[str, Any], int | None]:
        if isinstance(payload_or_id, int) and not isinstance(payload_or_id, bool):
            saved = self._repos.datasources.get(payload_or_id)
            if saved is None:
                raise OpsError(ErrorCode.NOT_FOUND, "数据源不存在")
            return saved, dict(saved), int(saved["id"])

        payload: dict[str, Any]
        if payload_or_id is None:
            payload = {}
        elif isinstance(payload_or_id, Mapping):
            payload = dict(payload_or_id)
        else:  # pragma: no cover - defensive
            raise OpsError(ErrorCode.VALIDATION_ERROR, "测试参数无效")

        raw_id = payload.get("datasource_id", payload.get("id"))
        datasource_id: int | None = None
        if raw_id not in (None, ""):
            try:
                datasource_id = int(raw_id)
            except (TypeError, ValueError) as exc:
                raise OpsError(
                    ErrorCode.VALIDATION_ERROR,
                    "datasource_id 无效",
                    details={"field": "datasource_id"},
                ) from exc

        row: dict[str, Any] | None = None
        if datasource_id is not None:
            row = self._repos.datasources.get(datasource_id)
            if row is None:
                raise OpsError(ErrorCode.NOT_FOUND, "数据源不存在")

        if row is None:
            spec = {
                field: payload[field]
                for field in _FIELD_NAMES
                if field in payload
            }
            return None, spec, None

        spec = dict(row)
        for field in _FIELD_NAMES:
            if field not in payload:
                continue
            value = payload[field]
            if field == "password" and (value is None or str(value) == ""):
                # The UI leaves the password blank when editing a saved entry.
                continue
            spec[field] = value
        return row, spec, datasource_id

    def _test_connection_sync(self, spec: Mapping[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        password = spec.get("password")
        base: dict[str, Any] = {
            "ok": False,
            "dialect": dialect_hint(spec),
            "server_version": None,
            "duration_ms": 0,
            "tables": {table: None for table in SOURCE_TABLES},
            "missing_tables": list(SOURCE_TABLES),
            "schema_ready": False,
            "message": "连接失败",
            "error": None,
        }
        try:
            url = build_datasource_url(spec)
        except ValueError as exc:
            message = _scrub(str(exc), password)
            base.update(error=message, message=message)
            base["duration_ms"] = int((time.perf_counter() - started) * 1000)
            return base

        try:
            url_password = make_url(url).password
        except Exception:  # pragma: no cover - build validated the URL
            url_password = None

        engine: Engine | None = None
        try:
            engine = create_source_engine(url, self._settings)
            dialect = dialect_name(engine)
            tables: dict[str, int | None] = {table: None for table in SOURCE_TABLES}
            missing: list[str] = []
            with engine.connect() as conn:
                conn.exec_driver_sql("SELECT 1")
                server_version = _server_version(conn, dialect)
                for table in SOURCE_TABLES:
                    if not _table_exists(conn, dialect, table):
                        missing.append(table)
                        continue
                    try:
                        count = conn.exec_driver_sql(
                            f"SELECT COUNT(*) FROM {table}"
                        ).scalar_one()
                        tables[table] = int(count)
                    except sa.exc.SQLAlchemyError:
                        tables[table] = None
            counts_unavailable = [
                table
                for table, count in tables.items()
                if count is None and table not in missing
            ]
            if missing:
                message = (
                    f"连接成功，但缺少 {len(missing)} 张表：{', '.join(missing)}"
                )
            elif counts_unavailable:
                message = (
                    "连接成功，但部分表行数统计超时："
                    f"{', '.join(counts_unavailable)}"
                )
            else:
                message = f"连接成功，{len(SOURCE_TABLES)}/{len(SOURCE_TABLES)} 张表可用"
            return {
                "ok": True,
                "dialect": dialect,
                "server_version": server_version,
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "tables": tables,
                "missing_tables": missing,
                "schema_ready": not missing,
                "message": message,
                "error": None,
            }
        except Exception as exc:
            message = _scrub(f"{type(exc).__name__}: {exc}", password, url_password)
            logger.warning(
                "datasource_test_failed",
                extra={"error": message[:300], "dialect": base["dialect"]},
            )
            base.update(error=message, message=message)
            base["duration_ms"] = int((time.perf_counter() - started) * 1000)
            return base
        finally:
            if engine is not None:
                engine.dispose()

    # --- runtime construction --------------------------------------------
    def build_runtime(self, url: str) -> SourceRuntime:
        dialect = _dialect_name_safe(url)
        try:
            url_password = make_url(url).password
        except Exception:  # pragma: no cover - URL already validated
            url_password = None
        try:
            engine = create_source_engine(url, self._settings)
        except Exception as exc:
            build_error = _scrub(f"{type(exc).__name__}: {exc}", url_password)
            logger.error(
                "datasource_engine_build_failed",
                extra={"error": build_error[:300], "dialect": dialect},
            )
            return SourceRuntime(None, None, False, build_error, dialect)
        available, probe_error = probe_source(engine)
        scrubbed_error = _scrub(probe_error, url_password) if probe_error else None
        source = SourceRepo(
            engine, settings=self._settings, diagnostics=self._repos.diagnostics
        )
        source.budget.breaker.reset()
        return SourceRuntime(engine, source, available, scrubbed_error, dialect)

    def runtime_from_row(self, row: Mapping[str, Any]) -> SourceRuntime:
        password = row.get("password")
        try:
            url = build_datasource_url(row)
        except ValueError as exc:
            message = _scrub(str(exc), password)
            return SourceRuntime(
                None, None, False, message, dialect_hint(row)
            )
        return self.build_runtime(url)

    # --- hot swap ---------------------------------------------------------
    async def hot_reload_source(
        self, container: AppContainer, datasource_row: Mapping[str, Any]
    ) -> dict[str, Any]:
        row = dict(datasource_row)
        datasource_id = int(row["id"])
        password = row.get("password")
        build_error: str | None
        try:
            url = build_datasource_url(row)
            fingerprint: str | None = source_fingerprint(row)
        except ValueError as exc:
            url = None
            fingerprint = None
            build_error = _scrub(str(exc), password)
        else:
            build_error = None

        runtime = (
            await asyncio.to_thread(self.build_runtime, url)
            if url is not None
            else SourceRuntime(
                None, None, False, build_error, dialect_hint(row)
            )
        )

        def _apply() -> dict[str, Any]:
            with self._reload_lock:
                return self._apply_reload(
                    container, datasource_id, fingerprint, runtime
                )

        result = await asyncio.to_thread(_apply)
        self._schedule_refresh(container)
        return result

    def _apply_reload(
        self,
        container: AppContainer,
        datasource_id: int,
        fingerprint: str | None,
        runtime: SourceRuntime,
    ) -> dict[str, Any]:
        old_engine = container.source_engine
        old_source = container.source_repo
        persisted = container.source_fingerprint
        if persisted is None:
            raw = self._repos.operations.get_state_json(SOURCE_FINGERPRINT_KEY)
            persisted = str(raw) if raw is not None else None

        should_clear = False
        if fingerprint is not None:
            if persisted is not None:
                should_clear = persisted != fingerprint
            else:
                should_clear = old_source is not None or has_read_model_data(
                    container.console_engine
                )
        elif old_source is not None and container.source_datasource_id != datasource_id:
            # Identity is unknown (invalid URL) but the row changed: don't mix.
            should_clear = True
        elif (
            container.source_datasource_id is not None
            and container.source_datasource_id != datasource_id
            and has_read_model_data(container.console_engine)
        ):
            # No current source, but stale rows belong to another datasource.
            should_clear = True

        cleared: dict[str, int] = {}

        def _swap() -> None:
            nonlocal cleared
            container.source_engine = runtime.engine
            container.source_repo = runtime.source
            container.source_available = runtime.available and runtime.source is not None
            container.source_error = runtime.error
            container.source_datasource_id = datasource_id
            container.source_fingerprint = fingerprint
            container.integrity_service.set_source(runtime.source)
            container.rollup_service.set_source(runtime.source)
            container.degraded_state.set(
                runtime.source is None or not container.source_available
            )
            if runtime.source is not None:
                runtime.source.budget.breaker.reset()
            if should_clear:
                cleared = clear_derived_data(container.console_engine)
            if fingerprint is not None:
                self._repos.operations.set_state(SOURCE_FINGERPRINT_KEY, fingerprint)
            if old_engine is not None and old_engine is not runtime.engine:
                old_engine.dispose()

        poller = container.poller
        if poller is not None:
            poller.replace_source(runtime.source, while_locked=_swap)
        else:  # pragma: no cover - bootstrap always builds a poller
            _swap()

        logger.info(
            "datasource_hot_reloaded",
            extra={
                "datasource_id": datasource_id,
                "dialect": runtime.dialect,
                "available": runtime.available,
                "cleared_tables": len(cleared),
            },
        )
        return {
            "datasource_id": datasource_id,
            "configured": runtime.source is not None,
            "available": runtime.available and runtime.source is not None,
            "dialect": runtime.dialect,
            "error": runtime.error,
            "cleared": cleared,
            "reloaded": True,
        }

    def clear_active_source(self, container: AppContainer) -> dict[str, Any]:
        """Detach the active source without deleting last-known read-model data."""
        old_engine = container.source_engine

        def _swap() -> None:
            container.source_engine = None
            container.source_repo = None
            container.source_available = False
            container.source_error = "数据源已删除"
            container.source_datasource_id = None
            container.source_fingerprint = None
            container.integrity_service.set_source(None)
            container.rollup_service.set_source(None)
            container.degraded_state.set(True)
            if old_engine is not None:
                old_engine.dispose()

        poller = container.poller
        with self._reload_lock:
            if poller is not None:
                poller.replace_source(None, while_locked=_swap)
            else:  # pragma: no cover - bootstrap always builds a poller
                _swap()
        return {"cleared_source": True}

    # --- active status ----------------------------------------------------
    def active_status(self, container: AppContainer) -> dict[str, Any]:
        active = self._repos.datasources.get_active()
        active_id = int(active["id"]) if active is not None else None
        if container.source_engine is not None:
            dialect = dialect_name(container.source_engine)
        elif active is not None:
            dialect = dialect_hint(active)
        else:
            dialect = DIALECT_NONE
        return {
            "configured": container.source_repo is not None or active_id is not None,
            "available": bool(container.source_available)
            and container.source_repo is not None,
            "dialect": dialect,
            "error": container.source_error,
            "active_id": active_id,
            "active_name": str(active["name"]) if active is not None else None,
        }

    # --- background refresh ----------------------------------------------
    async def aclose(self) -> None:
        """Cancel any in-flight datasource refresh tasks (lifespan shutdown)."""
        tasks = list(self._refresh_tasks)
        self._refresh_tasks.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _schedule_refresh(self, container: AppContainer) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # pragma: no cover - routes always run in a loop
            logger.warning("datasource_refresh_without_event_loop")
            return
        task = loop.create_task(self._refresh(container), name="datasource-refresh")
        self._refresh_tasks.add(task)
        task.add_done_callback(self._refresh_tasks.discard)

    @staticmethod
    async def _refresh(container: AppContainer) -> None:
        poller = container.poller
        if poller is not None:
            try:
                stats = await poller.run_once()
                error = stats.get("error")
                if error != TICK_BUSY:
                    if container.source_repo is None:
                        # Preserve the specific activation/build error.
                        container.source_available = False
                        container.degraded_state.set(True)
                    else:
                        container.source_available = error is None
                        container.source_error = str(error) if error else None
                        container.degraded_state.set(error is not None)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("datasource_refresh_poll_failed")
        try:
            await container.rollup_service.run_once_async()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("datasource_refresh_rollup_failed")


def _dialect_name_safe(url: str) -> str:
    try:
        return dialect_name(url)
    except Exception:  # pragma: no cover - malformed URL
        return DIALECT_NONE


__all__ = [
    "DatasourceService",
    "ENV_DATASOURCE_NAME",
    "SOURCE_FINGERPRINT_KEY",
    "SOURCE_TABLES",
    "SourceRuntime",
    "build_datasource_url",
    "clear_derived_data",
    "datasource_public",
    "dialect_hint",
    "has_read_model_data",
    "masked_datasource_url",
    "source_fingerprint",
]
