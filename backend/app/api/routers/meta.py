"""Public meta endpoints: liveness, readiness and UI flags (§4.3)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from ...errors import ErrorCode, OpsError
from ...store.engine import check_store_health
from ..deps import AppContainer, get_container

router = APIRouter(tags=["meta"])

API_VERSION = "v1"


@router.get("/healthz")
async def healthz(container: AppContainer = Depends(get_container)) -> dict[str, Any]:
    """Console liveness only — never probes the source database."""
    return {"status": "ok", "version": container.settings.version}


@router.get("/readyz")
async def readyz(container: AppContainer = Depends(get_container)) -> dict[str, Any]:
    health = check_store_health(container.console_engine)
    if not health.ok:
        raise OpsError(
            ErrorCode.INTERNAL,
            "控制台数据库不可用",
            status_code=503,
            details={"error": health.error},
        )
    return {"status": "ready", "schema_version": health.schema_version}


@router.get("/meta")
async def meta(container: AppContainer = Depends(get_container)) -> dict[str, Any]:
    settings = container.settings
    return {
        "version": settings.version,
        "api_version": API_VERSION,
        "title": settings.ui_title,
        "demo_mode": settings.demo_mode,
        "auth_mode": settings.auth_mode.value,
        "mutations_enabled": settings.mutations_enabled,
        "playground_enabled": settings.playground_enabled,
        "insecure_mode": settings.auth_mode.value == "none",
        "source_configured": container.source_repo is not None,
        "source_available": bool(container.source_available),
        "source_error": container.source_error,
        "ui": {
            "wall_route": "/wall",
            "poll_tiers": {"T0": 10, "T1": 30, "T2": 300},
            "degraded": container.is_degraded(),
        },
    }


__all__ = ["router"]
