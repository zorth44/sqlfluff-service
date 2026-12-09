"""Parse sqlfluff-service ``/api/v1/health`` payloads (§5.7).

Both response shapes are supported:

* HTTP 200: the health object is the body.
* HTTP 503: ``{"detail": <health object>, "request_id": "..."}``.

``overall_status`` comes from the body's ``status`` field, never the HTTP code
(a ``warning`` is returned with HTTP 200 and must not render green).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .enums import HealthStatus
from .models import KnownIssue

KNOWN_ISSUE_CONFIGURATION_NOTE = "服务使用 MYSQL_* 拆分配置时该检查可能误报"
KNOWN_ISSUE_HEALED_MESSAGE = (
    "已识别 MYSQL_* 拆分配置（数据库连接正常，已忽略上游 DATABASE_URL 误报）"
)
_KNOWN_ISSUE_MARKERS = ("DATABASE_URL", "Missing required configurations")
_CHECK_NAMES: tuple[str, ...] = (
    "database",
    "workers",
    "nfs",
    "disk_space",
    "system_resources",
    "configuration",
)
_STATUS_RANK: dict[HealthStatus, int] = {
    HealthStatus.HEALTHY: 0,
    HealthStatus.WARNING: 1,
    HealthStatus.UNHEALTHY: 2,
    HealthStatus.UNREACHABLE: 3,
}
_HEALTH_STATUS_ALIASES: dict[str, HealthStatus] = {
    "ok": HealthStatus.HEALTHY,
    "pass": HealthStatus.HEALTHY,
    "passing": HealthStatus.HEALTHY,
    "健康": HealthStatus.HEALTHY,
    "正常": HealthStatus.HEALTHY,
    "warn": HealthStatus.WARNING,
    "warning": HealthStatus.WARNING,
    "警告": HealthStatus.WARNING,
    "告警": HealthStatus.WARNING,
    "fail": HealthStatus.UNHEALTHY,
    "failed": HealthStatus.UNHEALTHY,
    "error": HealthStatus.UNHEALTHY,
    "unhealthy": HealthStatus.UNHEALTHY,
    "异常": HealthStatus.UNHEALTHY,
    "不健康": HealthStatus.UNHEALTHY,
    "unreachable": HealthStatus.UNREACHABLE,
    "不可达": HealthStatus.UNREACHABLE,
}


@dataclass(frozen=True, slots=True)
class ParsedWorker:
    worker_id: str
    hostname: str | None = None
    current_tasks: int = 0
    last_heartbeat: str | None = None


@dataclass(frozen=True, slots=True)
class ParsedHealth:
    http_status: int
    overall_status: HealthStatus
    checks: dict[str, Any] = field(default_factory=dict)
    known_issues: tuple[KnownIssue, ...] = ()
    workers: tuple[ParsedWorker, ...] = ()
    service_version: str | None = None
    environment: str | None = None
    disk_usage_percent: float | None = None
    cpu_usage_percent: float | None = None
    error: str | None = None
    request_id: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def reachable(self) -> bool:
        return self.error is None


def _map_status(value: Any) -> HealthStatus | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return HealthStatus(text.lower())
    except ValueError:
        return _HEALTH_STATUS_ALIASES.get(text.lower())


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any) -> int:
    if value is None or isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _check_mapping(checks: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    value = checks.get(name)
    return value if isinstance(value, Mapping) else {}


def _extract_workers(
    payload: Mapping[str, Any], checks: Mapping[str, Any]
) -> tuple[ParsedWorker, ...]:
    workers_check = _check_mapping(checks, "workers")
    raw = workers_check.get("workers")
    if raw is None:
        raw = payload.get("workers")
    if isinstance(raw, Mapping):
        raw = list(raw.values())
    if not isinstance(raw, (list, tuple)):
        return ()
    workers: list[ParsedWorker] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        worker_id = item.get("worker_id") or item.get("id")
        if not worker_id:
            continue
        heartbeat = item.get("last_heartbeat") or item.get("heartbeat_at")
        workers.append(
            ParsedWorker(
                worker_id=str(worker_id),
                hostname=(str(item["hostname"]) if item.get("hostname") is not None else None),
                current_tasks=_as_int(item.get("current_tasks", item.get("current_task_count"))),
                last_heartbeat=str(heartbeat) if heartbeat is not None else None,
            )
        )
    return tuple(workers)


def _known_issues(checks: Mapping[str, Any]) -> tuple[KnownIssue, ...]:
    configuration = _check_mapping(checks, "configuration")
    if not configuration:
        return ()
    text = " ".join(
        str(configuration.get(key) or "") for key in ("message", "error", "detail", "reason")
    )
    if any(marker in text for marker in _KNOWN_ISSUE_MARKERS):
        return (KnownIssue(check="configuration", note=KNOWN_ISSUE_CONFIGURATION_NOTE),)
    return ()


def _is_configuration_false_positive(checks: Mapping[str, Any]) -> bool:
    """True for the sqlfluff-service split ``MYSQL_*`` configuration bug.

    The service reports ``configuration: unhealthy`` (``Missing required
    configurations: [DATABASE_URL]``) even though the database check is green,
    because it validates the legacy monolithic DSN env var only.
    """
    configuration = _check_mapping(checks, "configuration")
    if not configuration:
        return False
    if _map_status(configuration.get("status")) is not HealthStatus.UNHEALTHY:
        return False
    text = " ".join(
        str(configuration.get(key) or "") for key in ("message", "error", "detail", "reason")
    )
    if not any(marker in text for marker in _KNOWN_ISSUE_MARKERS):
        return False
    database = _check_mapping(checks, "database")
    return _map_status(database.get("status")) is HealthStatus.HEALTHY


def _normalize_configuration(checks: Mapping[str, Any]) -> tuple[dict[str, Any], bool]:
    """Return a healed copy of ``checks`` when the false positive is present."""
    if not _is_configuration_false_positive(checks):
        return dict(checks), False
    normalized = dict(checks)
    configuration = dict(_check_mapping(checks, "configuration"))
    original_status = configuration.get("status")
    configuration["original_status"] = (
        str(original_status) if original_status is not None else "unhealthy"
    )
    configuration["status"] = HealthStatus.HEALTHY.value
    configuration["message"] = KNOWN_ISSUE_HEALED_MESSAGE
    normalized["configuration"] = configuration
    return normalized, True


def _overall_from_checks(checks: Mapping[str, Any]) -> HealthStatus:
    """Worst status among the six real checks (missing/unmapped are ignored)."""
    worst_rank = _STATUS_RANK[HealthStatus.HEALTHY]
    for name in _CHECK_NAMES:
        status = _map_status(_check_mapping(checks, name).get("status"))
        if status is None:
            continue
        worst_rank = max(worst_rank, _STATUS_RANK[status])
    for status, rank in _STATUS_RANK.items():
        if rank == worst_rank:
            # ``unreachable`` is a check-level failure for the overall badge.
            return HealthStatus.UNHEALTHY if status is HealthStatus.UNREACHABLE else status
    return HealthStatus.HEALTHY


def parse_health_response(
    http_status: int,
    body: Any,
    *,
    service_version: str | None = None,
) -> ParsedHealth:
    """Normalize a health response; never raises on malformed payloads."""
    request_id: str | None = None
    payload: Any = body

    if isinstance(body, Mapping):
        detail = body.get("detail")
        if isinstance(detail, Mapping):
            payload = detail
            raw_request_id = body.get("request_id")
            request_id = str(raw_request_id) if raw_request_id is not None else None
        elif http_status == 503 and isinstance(detail, str):
            return ParsedHealth(
                http_status=http_status,
                overall_status=HealthStatus.UNHEALTHY,
                error=detail,
                request_id=(
                    str(body.get("request_id")) if body.get("request_id") is not None else None
                ),
                raw=dict(body),
            )

    if not isinstance(payload, Mapping):
        return ParsedHealth(
            http_status=http_status,
            overall_status=HealthStatus.UNHEALTHY,
            error="invalid health payload (expected an object)",
            request_id=request_id,
        )

    raw_payload = dict(payload)
    checks = raw_payload.get("checks")
    checks = dict(checks) if isinstance(checks, Mapping) else {}
    checks, healed = _normalize_configuration(checks)

    overall = _map_status(raw_payload.get("status"))
    error: str | None = None
    if overall is None:
        overall = HealthStatus.UNHEALTHY
        error = "health payload is missing a valid status field"
    if raw_payload.get("error"):
        error = str(raw_payload["error"])
    if healed:
        # Recompute from the normalized checks: the sole upstream complaint was
        # the DATABASE_URL false positive, so a 503 must not render unhealthy.
        overall = _overall_from_checks(checks)
        error = None

    workers = _extract_workers(raw_payload, checks)
    known_issues = _known_issues(checks)

    disk_space = _check_mapping(checks, "disk_space")
    system_resources = _check_mapping(checks, "system_resources")
    configuration = _check_mapping(checks, "configuration")

    version = raw_payload.get("version") or raw_payload.get("service_version") or service_version
    environment = raw_payload.get("environment") or configuration.get("environment")

    return ParsedHealth(
        http_status=http_status,
        overall_status=overall,
        checks=checks,
        known_issues=known_issues,
        workers=workers,
        service_version=str(version) if version is not None else None,
        environment=str(environment) if environment is not None else None,
        disk_usage_percent=_as_float(
            disk_space.get("usage_percent", raw_payload.get("disk_usage_percent"))
        ),
        cpu_usage_percent=_as_float(
            system_resources.get("cpu_usage_percent", raw_payload.get("cpu_usage_percent"))
        ),
        error=error,
        request_id=request_id,
        raw=raw_payload,
    )


__all__ = [
    "KNOWN_ISSUE_CONFIGURATION_NOTE",
    "KNOWN_ISSUE_HEALED_MESSAGE",
    "ParsedHealth",
    "ParsedWorker",
    "parse_health_response",
]
