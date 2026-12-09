"""Extensible multi-service monitoring hub (``/ops-api/v1/plugins`` & ``/services``)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ...domain.enums import AuditResult, Permission
from ...errors import ErrorCode, OpsError
from ...services.auth_service import AuthIdentity
from ..deps import (
    AppContainer,
    audit_actor,
    get_container,
    parse_duration_seconds,
    request_id_of,
    require_perm,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["services"])


class ServiceTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plugin_type: str = Field(min_length=1, max_length=64)
    config: dict[str, Any] = Field(default_factory=dict)


class ServiceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: str = Field(min_length=1, max_length=255)
    plugin_type: str = Field(min_length=1, max_length=64)
    config: dict[str, Any] = Field(default_factory=dict)
    description: str = Field(default="", max_length=1000)
    group_name: str = Field(default="默认分组", max_length=100)
    enabled: bool = True
    poll_interval_s: int = Field(default=60, ge=10, le=86_400)

    def resolved_config(self) -> dict[str, Any]:
        """Accept plugin config fields either nested or flat in the body."""
        merged = dict(self.config)
        for key, value in (self.model_extra or {}).items():
            merged.setdefault(key, value)
        return merged


class ServiceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: str | None = Field(default=None, min_length=1, max_length=255)
    plugin_type: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=1000)
    group_name: str | None = Field(default=None, max_length=100)
    enabled: bool | None = None
    poll_interval_s: int | None = Field(default=None, ge=10, le=86_400)
    config: dict[str, Any] | None = None

    def resolved_config_patch(self) -> dict[str, Any] | None:
        merged: dict[str, Any] = dict(self.config or {})
        for key, value in (self.model_extra or {}).items():
            merged.setdefault(key, value)
        if merged:
            return merged
        return {} if self.config is not None else None


def _probe_fields(result: Mapping[str, Any]) -> dict[str, Any]:
    probe = result.get("probe")
    if not isinstance(probe, Mapping):
        return {}
    return {
        key: probe.get(key)
        for key in ("status", "latency_ms", "summary", "metrics", "details", "error")
    }


def _service_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {"healthy": 0, "warning": 0, "unhealthy": 0, "unreachable": 0}
    enabled = 0
    for item in items:
        status = str(item.get("last_status") or "unreachable")
        counts[status] = counts.get(status, 0) + 1
        if item.get("enabled"):
            enabled += 1
    return {
        "total": len(items),
        "enabled": enabled,
        **counts,
    }


def _audit(
    container: AppContainer,
    identity: AuthIdentity,
    request: Request,
    *,
    action: str,
    service_id: int | None,
    params: dict[str, Any],
    before_state: dict[str, Any] | None,
    result: AuditResult,
    detail: Any,
) -> None:
    try:
        container.audit_service.write(
            actor=audit_actor(identity, request),
            action=action,
            target_type="service",
            target_ids=[str(service_id)],
            params=params,
            before_state=before_state,
            result=result,
            result_detail=detail,
            request_id=request_id_of(request),
        )
    except Exception:  # pragma: no cover - audit must not break mutations
        logger.exception("service_audit_failed")


@router.get("/plugins")
async def list_plugins(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    plugins = container.service_hub_service.list_plugins()
    return {"items": plugins, "plugins": plugins}


@router.get("/services")
async def list_services(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    items = container.service_hub_service.list_services()
    groups = sorted({str(item.get("group_name") or "默认分组") for item in items})
    return {
        "items": items,
        "groups": groups,
        "summary": _service_summary(items),
    }


@router.post("/services/test")
async def test_service(
    body: ServiceTestRequest,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=False)
    ),
) -> dict[str, Any]:
    result = await container.service_hub_service.test_service(
        body.plugin_type, body.config
    )
    return {**result, **_probe_fields(result)}


@router.post("/services/probe-all")
async def probe_all_services(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=False)
    ),
) -> dict[str, Any]:
    return await container.service_hub_service.probe_all_enabled()


@router.post("/services")
async def create_service(
    request: Request,
    body: ServiceCreateRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=True)
    ),
) -> dict[str, Any]:
    result = await container.service_hub_service.create_service(
        name=body.name,
        plugin_type=body.plugin_type,
        config=body.resolved_config(),
        description=body.description,
        group_name=body.group_name,
        enabled=body.enabled,
        poll_interval_s=body.poll_interval_s,
    )
    _audit(
        container,
        identity,
        request,
        action="service.create",
        service_id=int(result["item"]["id"]),
        params={
            "name": body.name,
            "plugin_type": body.plugin_type,
            "config": result["item"].get("config"),
        },
        before_state=None,
        result=AuditResult.SUCCESS,
        detail={"probe": result["probe"]},
    )
    return {**result, **_probe_fields(result)}


@router.patch("/services/{service_id}")
async def update_service(
    service_id: int,
    request: Request,
    body: ServiceUpdateRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=True)
    ),
) -> dict[str, Any]:
    before = next(
        (
            item
            for item in container.service_hub_service.list_services()
            if int(item["id"]) == int(service_id)
        ),
        None,
    )
    if before is None:
        raise OpsError(ErrorCode.NOT_FOUND, "被监控服务不存在")
    fields = body.model_dump(exclude_unset=True)
    config_patch = body.resolved_config_patch()
    fields.pop("config", None)
    result = await container.service_hub_service.update_service(
        service_id, fields=fields, config_patch=config_patch
    )
    _audit(
        container,
        identity,
        request,
        action="service.update",
        service_id=service_id,
        params={
            "fields": sorted(fields),
            "config": result["item"].get("config"),
        },
        before_state={"name": before.get("name"), "plugin_type": before.get("plugin_type")},
        result=AuditResult.SUCCESS,
        detail={"probe": result["probe"]},
    )
    return {**result, **_probe_fields(result)}


@router.delete("/services/{service_id}")
async def delete_service(
    service_id: int,
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=True)
    ),
) -> dict[str, Any]:
    before = next(
        (
            item
            for item in container.service_hub_service.list_services()
            if int(item["id"]) == int(service_id)
        ),
        None,
    )
    deleted = container.service_hub_service.delete_service(service_id)
    _audit(
        container,
        identity,
        request,
        action="service.delete",
        service_id=service_id,
        params={},
        before_state=(
            {"name": before.get("name"), "plugin_type": before.get("plugin_type")}
            if before is not None
            else None
        ),
        result=AuditResult.SUCCESS if deleted else AuditResult.FAILURE,
        detail={"deleted": deleted},
    )
    return {"ok": deleted}


@router.post("/services/{service_id}/probe")
async def probe_service(
    service_id: int,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=False)
    ),
) -> dict[str, Any]:
    result = await container.service_hub_service.probe_service(service_id)
    return {**result, **_probe_fields(result)}


@router.get("/services/{service_id}/history")
async def service_history(
    service_id: int,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    window_hours: Annotated[int, Query(ge=1, le=168)] = 24,
    window: Annotated[str | None, Query(max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> dict[str, Any]:
    if window is not None and window.strip():
        seconds = parse_duration_seconds(window, default_seconds=window_hours * 3600)
        window_hours = max(1, min(168, int(round(seconds / 3600))))
    return container.service_hub_service.history(
        service_id, window_hours=window_hours, limit=limit
    )


__all__ = ["router"]
