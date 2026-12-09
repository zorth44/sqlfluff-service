"""Pulse overview and command-palette search (§4.3)."""

from __future__ import annotations

from typing import Annotated, Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query

from ...clock import utc_now_iso
from ...constants import ACTIVE_JOB_STATUSES
from ...domain.enums import Permission
from ...errors import ErrorCode, OpsError
from ...services import analytics_service
from ...services.job_service import build_job_summary
from ...store.models import read_model_jobs
from ..deps import (
    AppContainer,
    db_now,
    freshness_for,
    get_container,
    require_perm,
    source_clock,
    window_since_day,
)
from ._shared import (
    instance_pulses,
    queue_summary_degraded,
    queue_summary_payload,
    worker_pulse,
)

router = APIRouter(tags=["pulse"])

_ACTIVE = tuple(status.value for status in ACTIVE_JOB_STATUSES)


def _metric(
    value: float | int | None,
    *,
    spark: list[float] | None = None,
    delta_pct: float | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"value": value, "as_of": utc_now_iso()}
    if spark:
        payload["spark"] = spark
    if delta_pct is not None:
        payload["delta_pct"] = delta_pct
    return payload


def _delta(current: float | None, previous: float | None) -> float | None:
    if current is None or previous is None or previous == 0:
        return None
    return round((current - previous) / previous * 100.0, 2)


def _open_counts(container: AppContainer) -> tuple[int, int, int]:
    stmt = (
        sa.select(
            sa.func.count().label("jobs"),
            sa.func.coalesce(sa.func.sum(read_model_jobs.c.task_pending), 0).label(
                "pending"
            ),
            sa.func.coalesce(sa.func.sum(read_model_jobs.c.blocking_total), 0).label(
                "blocking"
            ),
        )
        .select_from(read_model_jobs)
        .where(read_model_jobs.c.status.in_(_ACTIVE))
    )
    with container.console_engine.connect() as conn:
        row = conn.execute(stmt).one()
    return int(row.jobs), int(row.pending), int(row.blocking)


def _alerts(container: AppContainer, workers: dict[str, int]) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    now = utc_now_iso()
    if container.is_degraded():
        alerts.append(
            {
                "id": "source_degraded",
                "severity": "warn",
                "title": "数据源不可用",
                "detail": "当前展示最近一次同步数据，写操作已暂停",
                "at": now,
                "href": "/instances",
            }
        )
    if workers.get("dead", 0) > 0:
        alerts.append(
            {
                "id": "workers_dead",
                "severity": "critical",
                "title": f"{workers['dead']} 个 worker 失联",
                "detail": "检查 worker 进程与心跳",
                "at": now,
                "href": "/queue",
            }
        )
    elif workers.get("silent", 0) > 0:
        alerts.append(
            {
                "id": "workers_silent",
                "severity": "warn",
                "title": f"{workers['silent']} 个 worker 心跳超时",
                "detail": "worker 可能处于静默状态",
                "at": now,
                "href": "/queue",
            }
        )
    for instance in instance_pulses(container):
        status = instance["overall_status"]
        if status in {"unhealthy", "unreachable"}:
            alerts.append(
                {
                    "id": f"instance_{instance['target_id']}",
                    "severity": "critical" if status == "unreachable" else "warn",
                    "title": f"实例 {instance['name']} {status}",
                    "detail": "打开实例详情查看健康检查",
                    "at": now,
                    "href": "/instances",
                }
            )
    return alerts[:10]


@router.get("/pulse/overview")
async def pulse_overview(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    try:
        queue = queue_summary_payload(container)
    except OpsError:
        queue = queue_summary_degraded()
    workers = worker_pulse(container)
    instances = instance_pulses(container)
    jobs_open, tasks_pending, blocking = _open_counts(container)

    trends_result = analytics_service.trends(container, window="7d", days=7)
    points: list[dict[str, Any]] = list(trends_result["points"])
    latest = points[-1] if points else {}
    previous = points[-2] if len(points) > 1 else {}
    sla_rows = container.repos.rollups.sla(
        since_day=window_since_day(7, clock=source_clock(container)),
        group_by="overall",
    )
    queue_p95 = sla_rows[0]["queue_p95_ms"] if sla_rows else None
    failure_spark = [
        float(point["failure_rate"])
        for point in points
        if point.get("failure_rate") is not None
    ]
    clean_spark = [
        float(point["clean_rate"])
        for point in points
        if point.get("clean_rate") is not None
    ]

    kpis = {
        "jobs_open": _metric(
            jobs_open,
            spark=[int(point.get("jobs") or 0) for point in points],
            delta_pct=_delta(latest.get("jobs"), previous.get("jobs")),
        ),
        "tasks_pending": _metric(
            tasks_pending,
            spark=[int(point.get("tasks") or 0) for point in points],
        ),
        "failure_rate": _metric(
            latest.get("failure_rate"),
            spark=failure_spark,
            delta_pct=_delta(latest.get("failure_rate"), previous.get("failure_rate")),
        ),
        "blocking": _metric(
            blocking,
            spark=[int(point.get("blocking") or 0) for point in points],
            delta_pct=_delta(latest.get("blocking"), previous.get("blocking")),
        ),
        "clean_rate": _metric(
            latest.get("clean_rate"),
            spark=clean_spark,
            delta_pct=_delta(latest.get("clean_rate"), previous.get("clean_rate")),
        ),
        "queue_wait_p95_ms": _metric(queue_p95),
    }
    freshness = freshness_for(container, "T0")
    return {
        "as_of": freshness["as_of"],
        "freshness": freshness,
        "degraded": container.is_degraded(),
        "queue": queue,
        "workers": workers,
        "instances": instances,
        "alerts": _alerts(container, workers),
        "kpis": kpis,
        "trends": points,
    }


@router.get("/search")
async def search(
    q: Annotated[str, Query(min_length=1)],
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    text = (q or "").strip()
    if len(text) < 2:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "搜索词至少需要 2 个字符",
            details={"field": "q"},
        )
    raw = container.repos.read_model.search(text, limit=10)
    clock_now = db_now(container)
    jobs = [build_job_summary(row, db_now=clock_now) for row in raw.get("jobs", [])]
    tasks = [
        {
            "task_id": str(row.get("task_id") or ""),
            "job_id": str(row.get("job_id") or ""),
            "file_name": row.get("file_name"),
            "status": str(row.get("status") or ""),
        }
        for row in raw.get("tasks", [])
    ]
    products = [
        {"value": str(row.get("value") or ""), "count": int(row.get("count") or 0)}
        for row in raw.get("products", [])
    ]
    return {"jobs": jobs, "tasks": tasks, "products": products}


__all__ = ["router"]
