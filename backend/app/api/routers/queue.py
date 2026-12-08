"""Queue summary, lanes and worker throughput (§4.3)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from ...api.responses import freshness_payload
from ...clock import (
    console_iso,
    lease_remaining_s,
    next_attempt_in_s,
    parse_ts,
    source_iso,
    utc_now,
)
from ...constants import LANE_SAMPLE_LIMIT
from ...domain.enums import Permission
from ...errors import ErrorCode, OpsError
from ...source.budget import SourceError
from ..deps import (
    AppContainer,
    get_container,
    parse_duration_seconds,
    require_perm,
    source_ops_error,
)
from ._shared import queue_summary_payload

router = APIRouter(tags=["queue"])

_LANE_ORDER: tuple[str, ...] = (
    "claimable",
    "backoff",
    "running",
    "expired_lease",
    "null_lease",
)


def _percentile(values: Sequence[int], fraction: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return int(ordered[min(rank, len(ordered)) - 1])


def _lane_sample(row: Mapping[str, Any], db_now: Any) -> dict[str, Any]:
    created = parse_ts(row.get("created_at"))
    age = int((db_now - created).total_seconds()) if created is not None else None
    return {
        "task_id": str(row.get("task_id") or ""),
        "job_id": str(row.get("job_id") or ""),
        "file_name": row.get("file_name"),
        "status": str(row.get("status") or ""),
        "created_age_s": age,
        "queue_wait_ms": row.get("queue_wait_ms"),
        "next_attempt_in_s": next_attempt_in_s(
            parse_ts(row.get("next_attempt_at")), db_now
        ),
        "lease_remaining_s": lease_remaining_s(
            parse_ts(row.get("lease_expires_at")), db_now
        ),
        "worker_id": row.get("worker_id"),
    }


@router.get("/queue/summary")
async def queue_summary(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    return queue_summary_payload(container)


@router.get("/queue/lanes")
async def queue_lanes(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    source = container.source_repo
    if source is None:
        raise OpsError(ErrorCode.DEGRADED_READ_MODEL_ONLY, "数据源不可用，无法读取队列")
    try:
        clock = source.clock()
        counts = source.queue_counts(clock.db_now)
        samples = source.lane_samples(clock.db_now, LANE_SAMPLE_LIMIT)
    except SourceError as exc:
        raise source_ops_error(exc) from exc
    lanes: list[dict[str, Any]] = []
    for lane_id in _LANE_ORDER:
        rows = samples.get(lane_id, [])
        ages: list[int] = []
        for row in rows:
            created = parse_ts(row.get("created_at"))
            if created is not None:
                ages.append(int((clock.db_now - created).total_seconds()))
        lanes.append(
            {
                "id": lane_id,
                "count": int(counts.get(lane_id) or 0),
                "p50_age_s": _percentile(ages, 0.50),
                "p95_age_s": _percentile(ages, 0.95),
                "claim_rate_60s": (
                    float(counts.get("claim_rate_60s") or 0.0)
                    if lane_id == "claimable"
                    else None
                ),
                "samples": [_lane_sample(row, clock.db_now) for row in rows],
            }
        )
    return {
        "as_of": console_iso(utc_now()),
        "db_now": source_iso(clock.db_now),
        "freshness": freshness_payload("T0", 0, console_iso(utc_now())),
        "lanes": lanes,
    }


@router.get("/queue/throughput")
async def queue_throughput(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    window: Annotated[str, Query()] = "60m",
) -> dict[str, Any]:
    seconds = parse_duration_seconds(window, default_seconds=3600)
    since = console_iso(utc_now() - timedelta(seconds=seconds))
    rows = container.repos.read_model.worker_throughput(since=since)
    aggregated: dict[str, dict[str, int]] = {}
    for row in rows:
        worker_id = str(row.get("worker_id") or "")
        outcome = str(row.get("outcome") or "")
        if not worker_id:
            continue
        entry = aggregated.setdefault(
            worker_id, {"completed": 0, "failed": 0}
        )
        if outcome == "SUCCESS":
            entry["completed"] += int(row.get("count") or 0)
        elif outcome == "FAILURE":
            entry["failed"] += int(row.get("count") or 0)
    return {
        "window_seconds": seconds,
        "rows": [
            {"worker_id": worker_id, **entry}
            for worker_id, entry in sorted(aggregated.items())
        ],
        "as_of": console_iso(utc_now()),
        "freshness": freshness_payload("T1", 0, console_iso(utc_now())),
    }


__all__ = ["router"]
