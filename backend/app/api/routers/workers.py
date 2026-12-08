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
from ..deps import AppContainer, db_now, get_container, require_perm
from ._shared import worker_info_payload, workers_payload

router = APIRouter(tags=["workers"])


@router.get("/workers")
async def list_workers(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    return {
        "items": workers_payload(container),
        "as_of": console_iso(utc_now()),
        "freshness": {
            "tier": "T0",
            "lag_seconds": 0,
            "as_of": console_iso(utc_now()),
        },
        "degraded": container.is_degraded(),
    }


@router.get("/workers/{worker_id}")
async def worker_detail(
    worker_id: str,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    snapshots = container.repos.read_model.latest_worker_snapshots()
    snapshot = next(
        (row for row in snapshots if str(row.get("worker_id")) == worker_id), None
    )
    if snapshot is None:
        raise OpsError(ErrorCode.NOT_FOUND, "Worker 不存在")
    clock_now = db_now(container)
    stmt = (
        sa.select(read_model_tasks)
        .where(read_model_tasks.c.worker_id == worker_id)
        .order_by(read_model_tasks.c.src_updated_at.desc())
        .limit(20)
    )
    with container.console_engine.connect() as conn:
        recent = [dict(row._mapping) for row in conn.execute(stmt)]
    return {
        "worker": worker_info_payload(container, snapshot, db_now=clock_now),
        "recent_tasks": [
            task_summary_from_read_model(row, db_now=clock_now) for row in recent
        ],
        "as_of": console_iso(utc_now()),
        "freshness": {
            "tier": "T0",
            "lag_seconds": 0,
            "as_of": console_iso(utc_now()),
        },
    }


__all__ = ["router"]
