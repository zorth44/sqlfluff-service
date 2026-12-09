"""Health parser: split MYSQL_* configuration false-positive auto-healing."""

from __future__ import annotations

from typing import Any

import pytest

from app.domain.enums import HealthStatus
from app.domain.health_parser import (
    KNOWN_ISSUE_HEALED_MESSAGE,
    parse_health_response,
)


def _check(status: str, message: str = "") -> dict[str, Any]:
    return {"status": status, "message": message}


def _payload(
    *,
    overall: str = "unhealthy",
    database: str = "healthy",
    workers: str = "healthy",
    nfs: str = "healthy",
    disk_space: str = "healthy",
    system_resources: str = "healthy",
    configuration: str = "unhealthy",
    configuration_message: str = "Missing required configurations: ['DATABASE_URL']",
    top_level_error: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": overall,
        "checks": {
            "database": _check(database, "数据库连接正常"),
            "workers": _check(workers, "8 active worker(s)"),
            "nfs": _check(nfs, "NFS share readable"),
            "disk_space": _check(disk_space, "Disk space OK"),
            "system_resources": _check(system_resources, "Resources OK"),
            "configuration": _check(configuration, configuration_message),
        },
    }
    if top_level_error is not None:
        payload["error"] = top_level_error
    return payload


def test_split_mysql_configuration_false_positive_is_healed() -> None:
    body = {"detail": _payload(), "request_id": "req-1"}
    parsed = parse_health_response(503, body)

    assert parsed.overall_status is HealthStatus.HEALTHY
    assert parsed.error is None
    configuration = parsed.checks["configuration"]
    assert configuration["status"] == "healthy"
    assert configuration["original_status"] == "unhealthy"
    assert configuration["message"] == KNOWN_ISSUE_HEALED_MESSAGE
    assert parsed.known_issues
    assert parsed.known_issues[0].check == "configuration"


def test_heal_keeps_warning_when_a_real_check_warns() -> None:
    body = {"detail": _payload(overall="warning", workers="warning")}
    parsed = parse_health_response(503, body)
    assert parsed.overall_status is HealthStatus.WARNING
    assert parsed.error is None
    assert parsed.checks["configuration"]["status"] == "healthy"


def test_heal_still_unhealthy_when_a_real_check_is_unhealthy() -> None:
    body = {"detail": _payload(nfs="unhealthy", configuration="unhealthy")}
    parsed = parse_health_response(503, body)
    assert parsed.overall_status is HealthStatus.UNHEALTHY
    assert parsed.checks["configuration"]["status"] == "healthy"


def test_heal_requires_healthy_database() -> None:
    body = {"detail": _payload(database="unhealthy")}
    parsed = parse_health_response(503, body)
    # The configuration complaint is not safe to ignore when the DB is down.
    assert parsed.overall_status is HealthStatus.UNHEALTHY
    assert parsed.checks["configuration"]["status"] == "unhealthy"
    assert "original_status" not in parsed.checks["configuration"]


def test_unrelated_configuration_failure_is_not_healed() -> None:
    body = {
        "detail": _payload(
            configuration_message="invalid LOG_LEVEL value",
            top_level_error="configuration invalid",
        )
    }
    parsed = parse_health_response(503, body)
    assert parsed.overall_status is HealthStatus.UNHEALTHY
    assert parsed.error == "configuration invalid"
    assert parsed.checks["configuration"]["status"] == "unhealthy"
    assert "original_status" not in parsed.checks["configuration"]


def test_heal_clears_missing_status_error() -> None:
    payload = _payload()
    payload.pop("status")
    parsed = parse_health_response(503, {"detail": payload})
    assert parsed.overall_status is HealthStatus.HEALTHY
    assert parsed.error is None


@pytest.mark.parametrize(
    ("configuration_message", "should_heal"),
    [
        ("Missing required configurations: ['DATABASE_URL']", True),
        ("DATABASE_URL is not configured", True),
        ("unknown configuration problem", False),
    ],
)
def test_heal_marker_detection(configuration_message: str, should_heal: bool) -> None:
    body = {"detail": _payload(configuration_message=configuration_message)}
    parsed = parse_health_response(503, body)
    assert (parsed.checks["configuration"]["status"] == "healthy") is should_heal
