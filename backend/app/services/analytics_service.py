"""Analytics reads over T2 rollups (§4.5)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from ..api.responses import freshness_payload
from ..clock import utc_now_iso
from ..errors import ErrorCode, OpsError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..api.deps import AppContainer


def _reference_now(container: AppContainer) -> datetime:
    """Source ``db_now`` (falling back to console UTC when degraded)."""
    from ..api.deps import db_now

    return db_now(container)


def _since_day(reference: datetime, days: int) -> str:
    return (reference.date() - timedelta(days=max(0, days - 1))).isoformat()


def _midpoint_day(reference: datetime, days: int) -> str:
    return (reference.date() - timedelta(days=max(0, days // 2))).isoformat()


def trends(
    container: AppContainer,
    *,
    window: str,
    days: int,
    product: str | None = None,
    dialect: str | None = None,
) -> dict[str, Any]:
    points = container.repos.rollups.trends(
        since_day=_since_day(_reference_now(container), days),
        product=product,
        dialect=dialect,
    )
    return {
        "window": window,
        "points": points,
        "as_of": utc_now_iso(),
        "freshness": freshness_payload("T2", 0, utc_now_iso()),
    }


def scorecards(
    container: AppContainer,
    *,
    dim: str,
    window: str,
    days: int,
    limit: int = 100,
    sort: str = "violations",
) -> dict[str, Any]:
    reference = _reference_now(container)
    rows = container.repos.rollups.scorecards(
        dim_type=dim,
        since_day=_since_day(reference, days),
        midpoint_day=_midpoint_day(reference, days),
        limit=max(1, min(limit, 100)),
        sort=sort,
    )
    cleaned = [
        {
            "value": str(row.get("value") or ""),
            "jobs": int(row.get("jobs") or 0),
            "tasks": int(row.get("tasks") or 0),
            "violations": int(row.get("violations") or 0),
            "blocking": int(row.get("blocking") or 0),
            "clean_rate": row.get("clean_rate"),
            "failure_rate": row.get("failure_rate"),
            "trend_pct": row.get("trend_pct"),
        }
        for row in rows
    ]
    return {
        "dim": dim,
        "window": window,
        "rows": cleaned,
        "as_of": utc_now_iso(),
        "freshness": freshness_payload("T2", 0, utc_now_iso()),
    }


def sla(
    container: AppContainer,
    *,
    window: str,
    days: int,
    group_by: str,
) -> dict[str, Any]:
    rows = container.repos.rollups.sla(
        since_day=_since_day(_reference_now(container), days), group_by=group_by
    )
    cleaned = [
        {
            "group": str(row.get("group") or ""),
            "n_tasks": int(row.get("n_tasks") or 0),
            "queue_p50_ms": row.get("queue_p50_ms"),
            "queue_p95_ms": row.get("queue_p95_ms"),
            "proc_p50_ms": row.get("proc_p50_ms"),
            "proc_p95_ms": row.get("proc_p95_ms"),
            "over_30m": int(row.get("over_30m") or 0),
        }
        for row in rows
    ]
    return {
        "window": window,
        "group_by": group_by,
        "rows": cleaned,
        "as_of": utc_now_iso(),
        "freshness": freshness_payload("T2", 0, utc_now_iso()),
    }


def rule_hotspots(
    container: AppContainer,
    *,
    window: str,
    days: int,
    product: str | None,
    dialect: str | None,
    limit: int,
    rule_names: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    rows = container.repos.rollups.rule_hotspots(
        since_day=_since_day(_reference_now(container), days),
        product=product,
        dialect=dialect,
        limit=max(1, min(limit, 100)),
    )
    names = dict(rule_names or {})
    cleaned = [
        {
            "rule_code": str(row.get("rule_code") or ""),
            "rule_name": row.get("rule_name") or names.get(str(row.get("rule_code") or "")),
            "severity_level": row.get("severity_level"),
            "hits": int(row.get("hits") or 0),
            "files": int(row.get("files") or 0),
            "appealed_hits": int(row.get("appealed_hits") or 0),
            "unmapped_hits": int(row.get("unmapped_hits") or 0),
        }
        for row in rows
    ]
    return {
        "window": window,
        "rows": cleaned,
        "as_of": utc_now_iso(),
        "freshness": freshness_payload("T2", 0, utc_now_iso()),
    }


def analytics_csv_header() -> tuple[str, ...]:
    return (
        "day",
        "jobs",
        "tasks",
        "violations",
        "blocking",
        "unmapped",
        "clean_files",
        "failure_rate",
        "clean_rate",
    )


def analytics_csv_rows(
    container: AppContainer,
    *,
    days: int,
    product: str | None = None,
    dialect: str | None = None,
) -> list[tuple[Any, ...]]:
    points: Sequence[Mapping[str, Any]] = container.repos.rollups.trends(
        since_day=_since_day(_reference_now(container), days),
        product=product,
        dialect=dialect,
    )
    return [
        (
            point.get("day"),
            point.get("jobs"),
            point.get("tasks"),
            point.get("violations"),
            point.get("blocking"),
            point.get("unmapped"),
            point.get("clean_files"),
            point.get("failure_rate"),
            point.get("clean_rate"),
        )
        for point in points
    ]


def validate_group_by(group_by: str) -> str:
    if group_by not in {"overall", "dialect", "product", "day"}:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "group_by 无效",
            details={"field": "group_by"},
        )
    return group_by


def validate_dim(dim: str) -> str:
    if dim not in {"product", "user", "dialect"}:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "dim 无效",
            details={"field": "dim"},
        )
    return dim


def validate_sort(sort: str) -> str:
    if sort not in {"violations", "blocking", "clean_rate", "jobs"}:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "sort 无效",
            details={"field": "sort"},
        )
    return sort


__all__ = [
    "analytics_csv_header",
    "analytics_csv_rows",
    "rule_hotspots",
    "scorecards",
    "sla",
    "trends",
    "validate_dim",
    "validate_group_by",
    "validate_sort",
]
