"""Worker registry, state and recent tasks (§4.3)."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends

from ...clock import console_iso, utc_now
from ...domain.enums import Permission
from ...errors import ErrorCode, OpsError
from ...services.job_service import task_summary_from_read_model
from ...store.models import read_model_tasks
from ..deps import (
    AppContainer,
    freshness_for,
    get_container,
    require_perm,
)
from ._shared import worker_detail_feed, workers_feed

router = APIRouter(tags=["workers"])


def _freshness(container: AppContainer, tier: str) -> dict[str, Any]:
    if tier == "T0":
        now = console_iso(utc_now())
        return {"tier": "T0", "lag_seconds": 0, "as_of": now}
    return freshness_for(container, "T1")


@router.get("/workers")
async def list_workers(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    feed = workers_feed(container)
    return {
        "items": feed.items,
        "as_of": console_iso(utc_now()),
        "freshness": _freshness(container, feed.tier),
        "degraded": feed.degraded or container.is_degraded(),
    }


@router.get("/workers/{worker_id}")
async def worker_detail(
    worker_id: str,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    feed = worker_detail_feed(container, worker_id)
    if feed is None:
        raise OpsError(ErrorCode.NOT_FOUND, "Worker 不存在")
    clock_now = feed.db_now
    stmt = (
        sa.select(read_model_tasks)
        .where(read_model_tasks.c.worker_id == worker_id)
        .order_by(read_model_tasks.c.src_updated_at.desc())
        .limit(20)
    )
    with container.console_engine.connect() as conn:
        recent = [dict(row._mapping) for row in conn.execute(stmt)]
    return {
        "worker": feed.worker,
        "recent_tasks": [
            task_summary_from_read_model(row, db_now=clock_now) for row in recent
        ],
        "as_of": console_iso(utc_now()),
        "freshness": _freshness(container, feed.tier),
        "degraded": feed.degraded or container.is_degraded(),
    }


__all__ = ["router"]
