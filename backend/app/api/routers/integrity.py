"""Integrity checks, forced runs and the live clock report (§4.3)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request

from ...api.responses import freshness_payload
from ...clock import utc_now_iso
from ...domain.enums import AuditResult, Permission
from ...errors import OpsError
from ...services.auth_service import AuthIdentity
from ..deps import (
    AppContainer,
    audit_actor,
    get_container,
    request_id_of,
    require_perm,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["integrity"])


def _integrity_payload(container: AppContainer, payload: dict[str, Any]) -> dict[str, Any]:
    run_id = payload.get("run_id")
    run: dict[str, Any] | None = None
    if isinstance(run_id, int):
        run = container.repos.diagnostics.get_integrity_run(run_id)
    error = payload.get("error")
    status = "failed" if error else str((run or {}).get("status") or "done")
    if status not in {"running", "done", "failed"}:
        status = "done"
    started_at = (run or {}).get("started_at") or payload.get("generated_at") or utc_now_iso()
    finished_at = (run or {}).get("finished_at")
    if status == "done" and not finished_at:
        finished_at = payload.get("generated_at") or utc_now_iso()
    as_of = str(payload.get("generated_at") or utc_now_iso())
    result: dict[str, Any] = {
        "status": status,
        "started_at": started_at,
        "finished_at": finished_at,
        "checks": payload.get("checks") or [],
        "clock": payload.get("clock"),
        "as_of": as_of,
        "freshness": freshness_payload("T3", 0, as_of),
    }
    if isinstance(run_id, int):
        result["id"] = run_id
    if payload.get("cached") is not None:
        result["cached"] = payload.get("cached")
    if error:
        result["error"] = error
    return result


@router.get("/integrity")
async def get_integrity(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    payload = await container.integrity_service.get_latest()
    return _integrity_payload(container, payload)


@router.post("/integrity/run")
async def run_integrity(
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.MUTATE_JOB, mutation=True)
    ),
) -> dict[str, Any]:
    result = AuditResult.FAILURE
    detail: Any = None
    try:
        payload = await container.integrity_service.run(triggered_by=identity.user_id)
        result = AuditResult.FAILURE if payload.get("error") else AuditResult.SUCCESS
        detail = {
            "checks": len(payload.get("checks") or []),
            "duration_ms": payload.get("duration_ms"),
            "error": payload.get("error"),
        }
        return _integrity_payload(container, payload)
    except OpsError as exc:
        detail = {"code": exc.code.value, "message": exc.message}
        raise
    finally:
        try:
            container.audit_service.write(
                actor=audit_actor(identity, request),
                action="integrity.run",
                target_type="system",
                target_ids=[],
                params={},
                result=result,
                result_detail=detail,
                request_id=request_id_of(request),
            )
        except Exception:  # pragma: no cover
            logger.exception("integrity_audit_failed")


@router.get("/integrity/clock")
async def integrity_clock(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    return await container.integrity_service.clock()


__all__ = ["router"]
