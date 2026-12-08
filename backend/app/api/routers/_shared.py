"""Payload builders shared by several routers (instances, workers, audit, queue)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa

from ...clock import (
    console_iso,
    heartbeat_age_s,
    lease_remaining_s,
    parse_ts,
    source_iso,
    utc_now,
    utc_now_iso,
)
from ...domain.health_parser import KNOWN_ISSUE_CONFIGURATION_NOTE
from ...errors import ErrorCode, OpsError
from ...source.budget import SourceError
from ...store.models import read_model_tasks
from ..deps import source_ops_error

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..deps import AppContainer


# ---------------------------------------------------------------------------
# Instances
# ---------------------------------------------------------------------------
def _json_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return dict(parsed) if isinstance(parsed, Mapping) else {}
    return {}


def _known_issues(checks: Mapping[str, Any]) -> list[dict[str, str]]:
    configuration = checks.get("configuration")
    if not isinstance(configuration, Mapping):
        return []
    text = " ".join(
        str(configuration.get(key) or "")
        for key in ("message", "error", "detail", "reason")
    )
    if "DATABASE_URL" in text or "Missing required configurations" in text:
        return [
            {"check": "configuration", "note": KNOWN_ISSUE_CONFIGURATION_NOTE}
        ]
    return []


def instance_health_payload(
    target: Mapping[str, Any],
    snapshot: Mapping[str, Any] | None,
) -> dict[str, Any]:
    checks = _json_dict(snapshot.get("checks_json")) if snapshot else {}
    overall_status = (
        str(snapshot.get("overall_status") or "unreachable")
        if snapshot is not None
        else "unreachable"
    )
    target_id = target.get("id", target.get("target_id"))
    return {
        "target_id": int(target_id) if target_id is not None else 0,
        "name": str(target.get("name") or ""),
        "base_url": str(target.get("base_url") or ""),
        "enabled": bool(int(target.get("enabled") or 0)),
        "reachable": overall_status != "unreachable",
        "http_status": snapshot.get("http_status") if snapshot else None,
        "response_ms": snapshot.get("response_ms") if snapshot else None,
        "overall_status": overall_status,
        "service_version": (
            (snapshot.get("service_version") if snapshot else None)
            or target.get("service_version")
        ),
        "environment": target.get("environment"),
        "checks": checks,
        "known_issues": _known_issues(checks),
        "checked_at": (
            str(snapshot.get("checked_at"))
            if snapshot is not None and snapshot.get("checked_at")
            else utc_now_iso()
        ),
        "error": (snapshot.get("error") if snapshot else None) or None,
    }


def latest_health_map(container: AppContainer) -> dict[int, dict[str, Any]]:
    return {
        int(row["target_id"]): row
        for row in container.repos.targets.latest_health_all()
        if row.get("target_id") is not None
    }


def instances_payload(container: AppContainer) -> list[dict[str, Any]]:
    health = latest_health_map(container)
    return [
        instance_health_payload(target, health.get(int(target["id"])))
        for target in container.repos.targets.list_targets()
    ]


def instance_pulses(container: AppContainer) -> list[dict[str, Any]]:
    health = latest_health_map(container)
    pulses: list[dict[str, Any]] = []
    for target in container.repos.targets.list_targets():
        snapshot = health.get(int(target["id"]))
        pulses.append(
            {
                "target_id": int(target["id"]),
                "name": str(target.get("name") or ""),
                "overall_status": (
                    str(snapshot.get("overall_status"))
                    if snapshot is not None
                    else "unreachable"
                ),
                "response_ms": snapshot.get("response_ms") if snapshot else None,
            }
        )
    return pulses


def instance_history_payload(
    container: AppContainer, target_id: int, *, since: str | None, limit: int = 500
) -> list[dict[str, Any]]:
    rows = container.repos.targets.health_history(target_id, since=since, limit=limit)
    return [
        {
            "id": row.get("id"),
            "checked_at": row.get("checked_at"),
            "http_status": row.get("http_status"),
            "response_ms": row.get("response_ms"),
            "overall_status": row.get("overall_status"),
            "service_version": row.get("service_version"),
            "checks": _json_dict(row.get("checks_json")),
            "error": row.get("error"),
        }
        for row in rows
    ]


# ---------------------------------------------------------------------------
# Workers
# ---------------------------------------------------------------------------
def _worker_task_rows(container: AppContainer, worker_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
    stmt = (
        sa.select(read_model_tasks)
        .where(
            read_model_tasks.c.worker_id == worker_id,
            read_model_tasks.c.status == "IN_PROGRESS",
        )
        .order_by(read_model_tasks.c.src_updated_at.desc())
        .limit(limit)
    )
    with container.console_engine.connect() as conn:
        return [dict(row._mapping) for row in conn.execute(stmt)]


def worker_info_payload(
    container: AppContainer,
    snapshot: Mapping[str, Any],
    *,
    db_now: datetime | None = None,
) -> dict[str, Any]:
    worker_id = str(snapshot.get("worker_id") or "")
    heartbeat = parse_ts(snapshot.get("heartbeat_at"))
    age = heartbeat_age_s(heartbeat, utc_now())
    clock_now = db_now or utc_now()
    tasks = [
        {
            "task_id": str(row.get("task_id") or ""),
            "job_id": str(row.get("job_id") or ""),
            "status": str(row.get("status") or "IN_PROGRESS"),
            "file_name": row.get("file_name"),
            "worker_id": row.get("worker_id"),
            "claimed_at": row.get("claimed_at"),
            "lease_remaining_s": lease_remaining_s(
                parse_ts(row.get("lease_expires_at")), clock_now
            ),
        }
        for row in _worker_task_rows(container, worker_id)
    ]
    return {
        "worker_id": worker_id,
        "hostname": str(snapshot.get("hostname") or ""),
        "pid": int(snapshot.get("pid") or 0),
        "status": str(snapshot.get("status") or ""),
        "state": str(snapshot.get("state") or "dead"),
        "heartbeat_age_s": max(0, int(age or 0)),
        "current_task_count": int(snapshot.get("current_task_count") or 0),
        "tasks": tasks,
        "version": None,
    }


def workers_payload(container: AppContainer) -> list[dict[str, Any]]:
    snapshots = container.repos.read_model.latest_worker_snapshots()
    return [worker_info_payload(container, snapshot) for snapshot in snapshots]


def worker_pulse(container: AppContainer) -> dict[str, int]:
    counts = {"active": 0, "silent": 0, "dead": 0, "stopped": 0}
    for snapshot in container.repos.read_model.latest_worker_snapshots():
        state = str(snapshot.get("state") or "dead")
        counts[state] = counts.get(state, 0) + 1
    return {
        "active": counts["active"],
        "silent": counts["silent"],
        "dead": counts["dead"],
        "stopped": counts["stopped"],
        "total": sum(counts.values()),
    }


# ---------------------------------------------------------------------------
# Queue
# ---------------------------------------------------------------------------
def queue_summary_payload(container: AppContainer) -> dict[str, Any]:
    source = container.source_repo
    if source is None:
        raise OpsError(ErrorCode.DEGRADED_READ_MODEL_ONLY, "数据源不可用，无法读取队列")
    try:
        clock = source.clock()
        counts = source.queue_counts(clock.db_now)
    except SourceError as exc:
        raise source_ops_error(exc) from exc
    return {
        "as_of": console_iso(utc_now()),
        "db_now": source_iso(clock.db_now),
        "pending_total": counts["pending_total"],
        "claimable": counts["claimable"],
        "backoff": counts["backoff"],
        "running": counts["running"],
        "expired_lease": counts["expired_lease"],
        "null_lease": counts["null_lease"],
        "oldest_pending_created_at": (
            source_iso(counts["oldest_pending_created_at"])
            if counts.get("oldest_pending_created_at") is not None
            else None
        ),
        "oldest_pending_age_s": counts.get("oldest_pending_age_s"),
        "claim_rate_60s": float(counts.get("claim_rate_60s") or 0.0),
        "degraded": False,
    }


def queue_summary_degraded() -> dict[str, Any]:
    now = console_iso(utc_now())
    return {
        "as_of": now,
        "db_now": now,
        "pending_total": 0,
        "claimable": 0,
        "backoff": 0,
        "running": 0,
        "expired_lease": 0,
        "null_lease": 0,
        "oldest_pending_created_at": None,
        "oldest_pending_age_s": None,
        "claim_rate_60s": 0.0,
        "degraded": True,
    }


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------
def _json_value(raw: Any, default: Any) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return raw


def audit_entry_payload(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row.get("id") or 0),
        "created_at": row.get("created_at"),
        "actor_id": row.get("actor_id"),
        "actor_name": str(row.get("actor_name") or ""),
        "actor_role": str(row.get("actor_role") or ""),
        "auth_mode": str(row.get("auth_mode") or ""),
        "action": str(row.get("action") or ""),
        "target_type": str(row.get("target_type") or ""),
        "target_ids": _json_value(row.get("target_ids_json"), []),
        "params": _json_value(row.get("params_json"), {}),
        "before_state": _json_value(row.get("before_state_json"), None),
        "result": str(row.get("result") or ""),
        "result_detail": _json_value(row.get("result_detail_json"), None),
        "service_request_id": row.get("service_request_id"),
        "duration_ms": row.get("duration_ms"),
        "request_id": str(row.get("request_id") or ""),
        "ip": row.get("ip"),
        "prev_hash": str(row.get("prev_hash") or ""),
        "entry_hash": str(row.get("entry_hash") or ""),
    }


def audit_entry_list(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [audit_entry_payload(row) for row in rows]


__all__ = [
    "audit_entry_list",
    "audit_entry_payload",
    "instance_health_payload",
    "instance_history_payload",
    "instance_pulses",
    "instances_payload",
    "latest_health_map",
    "queue_summary_degraded",
    "queue_summary_payload",
    "worker_info_payload",
    "worker_pulse",
    "workers_payload",
]
