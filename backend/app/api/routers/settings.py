"""Alert thresholds and rollup recompute (§4.3)."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Annotated, Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ...domain.enums import AuditResult, Permission
from ...errors import ErrorCode, OpsError
from ...services.auth_service import AuthIdentity
from ...store.models import alert_thresholds
from ..deps import (
    AppContainer,
    audit_actor,
    get_container,
    request_id_of,
    require_perm,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["settings"])

DEFAULT_THRESHOLDS: dict[str, Any] = {
    "jobs_open_warn": 20,
    "tasks_pending_warn": 100,
    "failure_rate_warn": 0.15,
    "blocking_warn": 1,
    "queue_wait_p95_ms_warn": 300_000,
    "over_30m_warn": 1,
    "worker_silent_s": 90,
    "worker_dead_s": 600,
    "finalizing_warn_s": 240,
    "accepted_warn_s": 900,
    "integrity_fail_warn": 1,
}


class ThresholdsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thresholds: dict[str, Any] = Field(default_factory=dict)


class RollupRecomputeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: int | None = Field(default=None, ge=1, le=400)


def _meta(container: AppContainer) -> tuple[int | None, str | None]:
    stmt = (
        sa.select(alert_thresholds.c.updated_by, alert_thresholds.c.updated_at)
        .order_by(alert_thresholds.c.updated_at.desc())
        .limit(1)
    )
    with container.console_engine.connect() as conn:
        row = conn.execute(stmt).first()
    if row is None:
        return None, None
    return (
        int(row[0]) if row[0] is not None else None,
        str(row[1]) if row[1] is not None else None,
    )


def _effective(container: AppContainer) -> dict[str, Any]:
    values = dict(DEFAULT_THRESHOLDS)
    values.update(container.repos.settings.list_all())
    return values


def _payload(container: AppContainer) -> dict[str, Any]:
    updated_by, updated_at = _meta(container)
    return {
        "thresholds": _effective(container),
        "updated_by": updated_by,
        "updated_at": updated_at,
    }


@router.get("/settings/thresholds")
async def get_thresholds(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    return _payload(container)


@router.put("/settings/thresholds")
async def update_thresholds(
    request: Request,
    body: ThresholdsUpdateRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_SETTINGS, mutation=True)
    ),
) -> dict[str, Any]:
    if len(body.thresholds) > 100:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "阈值条目过多",
            details={"field": "thresholds", "max": 100},
        )
    for key, value in body.thresholds.items():
        if not isinstance(key, str) or not key.strip():
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "阈值键必须是非空字符串",
                details={"field": "thresholds"},
            )
        try:
            json.dumps(value)
        except (TypeError, ValueError) as exc:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                f"阈值 {key} 不是有效 JSON",
                details={"field": "thresholds", "key": key},
            ) from exc
    before_state = _payload(container)
    container.repos.settings.put_many(
        body.thresholds, updated_by=identity.user_id
    )
    result = _payload(container)
    try:
        container.audit_service.write(
            actor=audit_actor(identity, request),
            action="settings.thresholds.update",
            target_type="settings",
            target_ids=sorted(body.thresholds),
            params={"keys": sorted(body.thresholds)},
            before_state={"thresholds": before_state["thresholds"]},
            result=AuditResult.SUCCESS,
            result_detail={"thresholds": result["thresholds"]},
            request_id=request_id_of(request),
        )
    except Exception:  # pragma: no cover
        logger.exception("settings_audit_failed")
    return result


@router.post("/settings/rollups/recompute")
async def recompute_rollups(
    request: Request,
    body: RollupRecomputeRequest | None = None,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_SETTINGS, mutation=True)
    ),
    days: Annotated[int | None, Query(ge=1, le=400)] = None,
) -> dict[str, Any]:
    resolved_days = (
        days
        if days is not None
        else (body.days if body is not None and body.days is not None else 90)
    )
    result_status = AuditResult.FAILURE
    detail: Any = None
    try:
        result = await asyncio.to_thread(
            container.rollup_service.rebuild, days=resolved_days
        )
        result_status = AuditResult.SUCCESS
        detail = {"days": resolved_days, "total_days": result.get("total_days")}
        return {"ok": True, "days": resolved_days, "result": result}
    except Exception as exc:
        detail = {"error": type(exc).__name__}
        raise OpsError(
            ErrorCode.INTERNAL, "汇总重算失败", details={"error": type(exc).__name__}
        ) from exc
    finally:
        try:
            container.audit_service.write(
                actor=audit_actor(identity, request),
                action="settings.rollups.recompute",
                target_type="settings",
                target_ids=[],
                params={"days": resolved_days},
                result=result_status,
                result_detail=detail,
                request_id=request_id_of(request),
            )
        except Exception:  # pragma: no cover
            logger.exception("rollup_audit_failed")


__all__ = ["DEFAULT_THRESHOLDS", "router"]
