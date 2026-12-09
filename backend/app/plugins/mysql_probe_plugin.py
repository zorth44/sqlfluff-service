"""Built-in MySQL instance probe.

Read-only monitoring of any internal MySQL instance: connectivity, version,
threads connected, uptime, slow queries, total questions and the ``read_only``
flag.  The password never leaves the config blob unmasked and is scrubbed from
driver error messages before they reach an API response or a log line.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Mapping
from typing import Any, cast

from ..logging import redact
from .base import (
    PluginConfigError,
    PluginFieldSpec,
    PluginMetadata,
    ProbeResult,
    ProbeStatus,
    ServicePlugin,
)

_STATUS_VARIABLES = (
    "Threads_connected",
    "Uptime",
    "Slow_queries",
    "Questions",
)


def _scrub(message: str, secret: Any) -> str:
    text = str(message)
    if secret is not None and str(secret):
        text = text.replace(str(secret), "[REDACTED]")
    return redact(text)


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


class MysqlProbePlugin(ServicePlugin):
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            plugin_type="mysql_probe",
            display_name="MySQL 实例",
            category="数据库",
            description="只读探测任意内部 MySQL 实例：连接、版本、连接数、慢查询与只读状态。",
            icon="mysql",
            capabilities=("connectivity", "version", "metrics", "read_only"),
            config_schema=(
                PluginFieldSpec(
                    key="host",
                    label="主机",
                    field_type="text",
                    required=True,
                    placeholder="mysql.intra",
                ),
                PluginFieldSpec(
                    key="port",
                    label="端口",
                    field_type="number",
                    default=3306,
                ),
                PluginFieldSpec(
                    key="username",
                    label="用户名",
                    field_type="text",
                    required=True,
                    placeholder="ops_ro",
                ),
                PluginFieldSpec(
                    key="password",
                    label="密码",
                    field_type="password",
                    required=True,
                ),
                PluginFieldSpec(
                    key="database",
                    label="数据库",
                    field_type="text",
                    help_text="可选，留空则连接实例默认库",
                ),
                PluginFieldSpec(
                    key="timeout_s",
                    label="超时（秒）",
                    field_type="number",
                    default=5.0,
                ),
            ),
        )

    def validate_config(self, config: Mapping[str, Any]) -> dict[str, Any]:
        normalized = super().validate_config(config)
        port = int(normalized.get("port") or 3306)
        if not 1 <= port <= 65535:
            raise PluginConfigError("端口必须在 1..65535 之间", field_key="port")
        normalized["port"] = port
        host = str(normalized.get("host") or "").strip()
        if not host:
            raise PluginConfigError("主机为必填项", field_key="host")
        normalized["host"] = host
        return normalized

    async def probe(self, config: Mapping[str, Any]) -> ProbeResult:
        try:
            normalized = self.validate_config(config)
        except PluginConfigError as exc:
            return ProbeResult(
                status="unreachable", latency_ms=0, summary="配置无效", error=str(exc)
            )
        return await asyncio.to_thread(self._probe_sync, normalized)

    def _probe_sync(self, config: Mapping[str, Any]) -> ProbeResult:
        password = config.get("password")
        host = str(config["host"])
        port = int(config["port"])
        username = str(config.get("username") or "")
        database_name = config.get("database")
        timeout_s = max(1.0, float(config.get("timeout_s") or 5.0))
        timeout_i = max(1, int(round(timeout_s)))
        started = time.perf_counter()
        connection: Any = None
        version: str | None = None
        status_values: dict[str, int | None] = {}
        read_only: int | None = None
        warnings: list[str] = []
        try:
            import pymysql  # type: ignore[import-untyped]
            import pymysql.cursors  # type: ignore[import-untyped]

            connection = pymysql.connect(
                host=host,
                port=port,
                user=username,
                password="" if password is None else str(password),
                database=str(database_name) if database_name else None,
                connect_timeout=timeout_i,
                read_timeout=timeout_i,
                write_timeout=timeout_i,
                charset="utf8mb4",
                autocommit=True,
                cursorclass=pymysql.cursors.DictCursor,
            )
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 AS ok")
                cursor.fetchone()

                cursor.execute("SELECT VERSION() AS version")
                version_row = cursor.fetchone() or {}
                version = str(version_row.get("version") or "") or None

                try:
                    placeholders = ", ".join(["%s"] * len(_STATUS_VARIABLES))
                    cursor.execute(
                        "SHOW GLOBAL STATUS WHERE Variable_name IN "
                        f"({placeholders})",
                        list(_STATUS_VARIABLES),
                    )
                    for row in cursor.fetchall() or []:
                        name = str(row.get("Variable_name") or "").lower()
                        for expected in _STATUS_VARIABLES:
                            if name == expected.lower():
                                status_values[expected] = _as_int(row.get("Value"))
                except Exception as exc:
                    warnings.append(
                        _scrub(
                            f"status metrics unavailable: {type(exc).__name__}",
                            password,
                        )
                    )

                try:
                    cursor.execute("SELECT @@read_only AS read_only")
                    read_only_row = cursor.fetchone() or {}
                    read_only = _as_int(read_only_row.get("read_only"))
                except Exception as exc:
                    warnings.append(
                        _scrub(f"read_only unavailable: {type(exc).__name__}", password)
                    )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            message = _scrub(f"{type(exc).__name__}: {exc}", password)
            return ProbeResult(
                status="unreachable",
                latency_ms=latency_ms,
                summary="MySQL 连接失败",
                metrics={},
                details={"host": host, "port": port, "database": database_name},
                error=message[:1000],
            )
        finally:
            if connection is not None:
                with contextlib.suppress(Exception):  # pragma: no cover - defensive
                    connection.close()

        latency_ms = int((time.perf_counter() - started) * 1000)
        metrics = {
            "server_version": version,
            "threads_connected": status_values.get("Threads_connected"),
            "uptime_s": status_values.get("Uptime"),
            "slow_queries": status_values.get("Slow_queries"),
            "questions": status_values.get("Questions"),
            "read_only": read_only,
        }
        status = "healthy"
        error: str | None = None
        if warnings:
            status = "warning"
            error = "; ".join(warnings)
        parts = [f"MySQL {version or '未知版本'}"]
        if metrics["threads_connected"] is not None:
            parts.append(f"连接数 {metrics['threads_connected']}")
        if read_only is not None:
            parts.append("只读" if read_only else "可写")
        summary = " · ".join(parts)
        return ProbeResult(
            status=cast(ProbeStatus, status),
            latency_ms=latency_ms,
            summary=summary,
            metrics=metrics,
            details={
                "host": host,
                "port": port,
                "database": database_name,
                "warnings": warnings,
            },
            error=error,
        )


__all__ = ["MysqlProbePlugin"]
