"""Built-in generic HTTP microservice probe.

Works with any internal HTTP service: GET/HEAD a health path, compare the HTTP
status, optionally assert a substring or read a status field from a JSON body.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from typing import Any

import httpx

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

_STATUS_ALIASES: dict[str, ProbeStatus] = {
    "ok": "healthy",
    "up": "healthy",
    "pass": "healthy",
    "passing": "healthy",
    "healthy": "healthy",
    "running": "healthy",
    "ready": "healthy",
    "正常": "healthy",
    "健康": "healthy",
    "warn": "warning",
    "warning": "warning",
    "degraded": "warning",
    "告警": "warning",
    "fail": "unhealthy",
    "failed": "unhealthy",
    "error": "unhealthy",
    "down": "unhealthy",
    "unhealthy": "unhealthy",
    "异常": "unhealthy",
}
_RANK: dict[ProbeStatus, int] = {
    "healthy": 0,
    "warning": 1,
    "unhealthy": 2,
    "unreachable": 3,
}


def _worst(left: ProbeStatus, right: ProbeStatus) -> ProbeStatus:
    return left if _RANK[left] >= _RANK[right] else right


def _json_path(body: Any, path: str) -> Any:
    current = body
    for part in path.split("."):
        if not part:
            continue
        if isinstance(current, Mapping):
            current = current.get(part)
        elif isinstance(current, list) and part.isdigit():
            index = int(part)
            current = current[index] if 0 <= index < len(current) else None
        else:
            return None
        if current is None:
            return None
    return current


class HttpGenericPlugin(ServicePlugin):
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            plugin_type="http_generic",
            display_name="通用 HTTP 服务",
            category="内部服务",
            description="探测任意内部 HTTP 微服务的健康端点，支持状态码、响应内容和 JSON 状态字段。",
            icon="http",
            capabilities=("health", "latency"),
            config_schema=(
                PluginFieldSpec(
                    key="base_url",
                    label="服务地址",
                    field_type="text",
                    required=True,
                    placeholder="http://config-center:8080",
                ),
                PluginFieldSpec(
                    key="health_path",
                    label="健康检查路径",
                    field_type="text",
                    default="/health",
                    placeholder="/health",
                ),
                PluginFieldSpec(
                    key="method",
                    label="请求方法",
                    field_type="select",
                    default="GET",
                    options=(
                        {"value": "GET", "label": "GET"},
                        {"value": "HEAD", "label": "HEAD"},
                    ),
                ),
                PluginFieldSpec(
                    key="expected_status",
                    label="期望状态码",
                    field_type="number",
                    default=200,
                ),
                PluginFieldSpec(
                    key="json_status_field",
                    label="JSON 状态字段",
                    field_type="text",
                    placeholder="status",
                    help_text="可选，支持点号路径，如 data.status",
                ),
                PluginFieldSpec(
                    key="expected_body_contains",
                    label="响应包含文本",
                    field_type="text",
                    help_text="可选，响应正文必须包含该子串",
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
        expected = normalized.get("expected_status")
        expected_status = int(expected if expected is not None else 200)
        if not 100 <= expected_status <= 599:
            raise PluginConfigError(
                "期望状态码必须在 100..599 之间", field_key="expected_status"
            )
        normalized["expected_status"] = expected_status
        return normalized

    async def probe(self, config: Mapping[str, Any]) -> ProbeResult:
        try:
            normalized = self.validate_config(config)
        except PluginConfigError as exc:
            return ProbeResult(
                status="unreachable", latency_ms=0, summary="配置无效", error=str(exc)
            )

        base_url = str(normalized["base_url"])
        health_path = str(normalized.get("health_path") or "/health")
        path = "/" + health_path.lstrip("/")
        url = f"{base_url}{path}"
        method = str(normalized.get("method") or "GET").upper()
        expected_status = int(normalized["expected_status"])
        timeout_s = float(normalized.get("timeout_s") or 5.0)
        verify = bool(normalized.get("tls_verify"))
        json_field = normalized.get("json_status_field")
        body_contains = normalized.get("expected_body_contains")
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                verify=verify,
                follow_redirects=False,
                trust_env=False,
                timeout=httpx.Timeout(timeout_s),
            ) as client:
                response = await client.request(
                    method,
                    url,
                    headers={"Accept": "application/json, text/plain, */*"},
                )
                http_status = response.status_code
                body_text = response.text
                content_type = response.headers.get("Content-Type", "")
        except httpx.TimeoutException as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return ProbeResult(
                status="unreachable",
                latency_ms=latency_ms,
                summary="健康检查超时",
                details={"url": url, "method": method},
                error=redact(f"timeout: {type(exc).__name__}"),
            )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return ProbeResult(
                status="unreachable",
                latency_ms=latency_ms,
                summary="服务不可达",
                details={"url": url, "method": method},
                error=redact(f"{type(exc).__name__}: {exc}"),
            )

        latency_ms = int((time.perf_counter() - started) * 1000)
        status: ProbeStatus = "healthy"
        error: str | None = None
        json_status_value: Any = None
        json_status: str | None = None
        if http_status != expected_status:
            status = "unhealthy"
            error = f"HTTP {http_status}（期望 {expected_status}）"
        if body_contains:
            needle = str(body_contains)
            if needle not in body_text:
                status = _worst(status, "warning")
                error = error or f"响应未包含 {needle!r}"
        if json_field:
            try:
                parsed_body: Any = json.loads(body_text) if body_text else None
            except ValueError:
                parsed_body = None
                status = _worst(status, "warning")
                error = error or "响应不是有效 JSON"
            else:
                json_status_value = _json_path(parsed_body, str(json_field))
                if isinstance(json_status_value, str):
                    json_status = json_status_value.strip().lower()
                    mapped = _STATUS_ALIASES.get(json_status)
                    if mapped is not None:
                        status = _worst(status, mapped)
                        if mapped in {"warning", "unhealthy"}:
                            error = error or f"状态字段 {json_field}={json_status_value}"

        summary = f"HTTP {http_status}"
        if json_status is not None:
            summary = f"{summary} · {json_field}={json_status}"
        if status == "healthy":
            summary = f"健康 · {summary}"
        elif status == "warning":
            summary = f"告警 · {summary}"
        else:
            summary = f"异常 · {summary}"
        details = {
            "url": url,
            "method": method,
            "http_status": http_status,
            "content_type": content_type,
            "json_status_field": json_field,
            "json_status_value": json_status_value,
            "body_preview": body_text[:500],
        }
        metrics = {
            "http_status": http_status,
            "body_bytes": len(body_text.encode("utf-8", errors="replace")),
        }
        return ProbeResult(
            status=status,
            latency_ms=latency_ms,
            summary=summary,
            metrics=metrics,
            details=details,
            error=error,
        )


__all__ = ["HttpGenericPlugin"]
