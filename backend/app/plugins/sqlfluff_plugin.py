"""Built-in ``sqlfluff`` service plugin.

Probes the canonical ``/api/v1/health`` endpoint and normalizes both response
shapes (HTTP 200 body and HTTP 503 ``{"detail": ...}``) through the console's
fixed :mod:`app.domain.health_parser`.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from typing import Any, cast

import httpx

from ..domain.health_parser import parse_health_response
from ..logging import redact
from .base import (
    PluginConfigError,
    PluginFieldSpec,
    PluginMetadata,
    ProbeResult,
    ProbeStatus,
    ServicePlugin,
    require_http_url,
)

HEALTH_PATH = "/api/v1/health"
_STATUS_LABELS = {
    "healthy": "健康",
    "warning": "告警",
    "unhealthy": "异常",
    "unreachable": "不可达",
}


class SqlfluffPlugin(ServicePlugin):
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            plugin_type="sqlfluff",
            display_name="SQL 核验服务",
            category="SQL 核验",
            description="监控 sqlfluff-service 的深度健康检查、Worker 与队列能力。",
            icon="sqlfluff",
            capabilities=(
                "health",
                "queue",
                "jobs",
                "violations",
                "sql_check",
                "integrity",
            ),
            config_schema=(
                PluginFieldSpec(
                    key="base_url",
                    label="服务地址",
                    field_type="text",
                    required=True,
                    placeholder="http://sqlfluff-service:8000",
                    help_text="服务根地址，健康检查路径固定为 /api/v1/health",
                ),
                PluginFieldSpec(
                    key="timeout_s",
                    label="超时（秒）",
                    field_type="number",
                    default=5.0,
                ),
                PluginFieldSpec(
                    key="tls_verify",
                    label="校验 TLS 证书",
                    field_type="boolean",
                    default=False,
                ),
            ),
        )

    def validate_config(self, config: Mapping[str, Any]) -> dict[str, Any]:
        normalized = super().validate_config(config)
        normalized["base_url"] = require_http_url(
            normalized.get("base_url"), field_key="base_url"
        )
        return normalized

    async def probe(self, config: Mapping[str, Any]) -> ProbeResult:
        try:
            normalized = self.validate_config(config)
        except PluginConfigError as exc:
            return ProbeResult(
                status="unreachable",
                latency_ms=0,
                summary="配置无效",
                error=str(exc),
            )

        url = f"{normalized['base_url']}{HEALTH_PATH}"
        timeout_s = float(normalized.get("timeout_s") or 5.0)
        verify = bool(normalized.get("tls_verify"))
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                verify=verify,
                follow_redirects=False,
                trust_env=False,
                timeout=httpx.Timeout(timeout_s),
            ) as client:
                response = await client.get(
                    url, headers={"Accept": "application/json"}
                )
                body_bytes = response.content
                http_status = response.status_code
        except httpx.TimeoutException as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return ProbeResult(
                status="unreachable",
                latency_ms=latency_ms,
                summary="健康检查超时",
                metrics={"http_status": None},
                details={"url": url},
                error=redact(f"timeout: {type(exc).__name__}"),
            )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return ProbeResult(
                status="unreachable",
                latency_ms=latency_ms,
                summary="服务不可达",
                metrics={"http_status": None},
                details={"url": url},
                error=redact(f"{type(exc).__name__}: {exc}"),
            )

        latency_ms = int((time.perf_counter() - started) * 1000)
        try:
            body: Any = json.loads(body_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            body = None

        parsed = parse_health_response(http_status, body)
        status = parsed.overall_status.value
        error = parsed.error
        if http_status not in (200, 503) and status == "healthy":
            # A non-health HTTP status never renders green even if a proxy
            # injected a valid-looking body.
            status = "unhealthy"
            error = error or f"HTTP {http_status}"
        label = _STATUS_LABELS.get(status, status)
        version = parsed.service_version or "未知版本"
        summary = f"{label} · HTTP {http_status} · {version}"
        checks = parsed.checks
        metrics: dict[str, Any] = {
            "http_status": http_status,
            "checks_total": len(checks),
            "checks_healthy": sum(
                1
                for check in checks.values()
                if isinstance(check, Mapping) and check.get("status") == "healthy"
            ),
            "workers_active": len(parsed.workers),
            "disk_usage_percent": parsed.disk_usage_percent,
            "cpu_usage_percent": parsed.cpu_usage_percent,
            "service_version": parsed.service_version,
            "environment": parsed.environment,
        }
        details: dict[str, Any] = {
            "url": url,
            "checks": checks,
            "known_issues": [
                {"check": issue.check, "note": issue.note}
                for issue in parsed.known_issues
            ],
            "request_id": parsed.request_id,
        }
        return ProbeResult(
            status=cast(ProbeStatus, status),
            latency_ms=latency_ms,
            summary=summary,
            metrics=metrics,
            details=details,
            error=error,
        )


__all__ = ["HEALTH_PATH", "SqlfluffPlugin"]
