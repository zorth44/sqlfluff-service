"""Demo-mode reset (§4.3, §7.1)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request

from ...domain.enums import AuditResult, Permission
from ...errors import ErrorCode, OpsError
from ...services.auth_service import AuthIdentity
from ..deps import (
    AppContainer,
    audit_actor,
    get_container,
    request_id_of,
    require_perm,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["demo"])


@router.post("/demo/reset")
async def demo_reset(
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_SETTINGS, mutation=True)
    ),
) -> dict[str, Any]:
    if not container.settings.demo_mode:
        raise OpsError(ErrorCode.FORBIDDEN, "演示模式未启用")
    result_status = AuditResult.FAILURE
    detail: Any = None
    try:
        summary = await container.demo_service.reset()
        container.integrity_service.invalidate()
        container.cache.clear()
        result_status = AuditResult.SUCCESS
        detail = {
            "jobs": (summary.get("seed") or {}).get("jobs"),
            "tasks": (summary.get("seed") or {}).get("tasks"),
        }
        return {
            "ok": True,
            "message": "演示数据已重置",
            "seed": summary.get("seed"),
            "reset_at": summary.get("reset_at"),
        }
    except OpsError as exc:
        detail = {"code": exc.code.value, "message": exc.message}
        raise
    except Exception as exc:
        detail = {"error": type(exc).__name__}
        logger.exception("demo_reset_failed")
        raise OpsError(
            ErrorCode.INTERNAL, "演示数据重置失败", details={"error": type(exc).__name__}
        ) from exc
    finally:
        try:
            container.audit_service.write(
                actor=audit_actor(identity, request),
                action="demo.reset",
                target_type="system",
                target_ids=[],
                params={},
                result=result_status,
                result_detail=detail,
                request_id=request_id_of(request),
            )
        except Exception:  # pragma: no cover
            logger.exception("demo_reset_audit_failed")


__all__ = ["router"]
