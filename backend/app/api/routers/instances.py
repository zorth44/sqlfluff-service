"""Instance registry CRUD with SSRF validation, on-demand checks and audit (§4.3)."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from ...clock import console_iso, utc_now
from ...config import Settings
from ...domain.enums import AuditResult, Permission
from ...errors import ErrorCode, OpsError
from ...services.auth_service import AuthIdentity
from ...upstream.ssrf import (
    SSRFError,
    TargetPolicy,
    normalize_base_url,
    validate_target_url,
)
from ..deps import (
    AppContainer,
    audit_actor,
    get_container,
    parse_duration_seconds,
    request_id_of,
    require_perm,
)
from ._shared import (
    instance_health_payload,
    instance_history_payload,
    instances_payload,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["instances"])


class InstanceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=255)
    base_url: str = Field(min_length=1, max_length=1024)
    enabled: bool = True
    tls_verify: bool = True
    ca_bundle_path: str | None = Field(default=None, max_length=1024)


class InstanceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=255)
    base_url: str | None = Field(default=None, min_length=1, max_length=1024)
    enabled: bool | None = None
    tls_verify: bool | None = None
    ca_bundle_path: str | None = Field(default=None, max_length=1024)


def _validate_base_url(settings: Settings, base_url: str) -> str:
    normalized = normalize_base_url(base_url)
    try:
        validate_target_url(normalized, TargetPolicy.from_settings(settings))
    except SSRFError as exc:
        raise OpsError(ErrorCode.TARGET_BLOCKED, str(exc)) from exc
    return normalized


def _target_or_404(container: AppContainer, target_id: int) -> dict[str, Any]:
    row = container.repos.targets.get(int(target_id))
    if row is None:
        raise OpsError(ErrorCode.NOT_FOUND, "实例不存在")
    return row


def _audit(
    container: AppContainer,
    identity: AuthIdentity,
    request: Request,
    *,
    action: str,
    target_ids: list[Any],
    params: dict[str, Any],
    before_state: dict[str, Any] | None,
    result: AuditResult,
    detail: Any,
) -> None:
    try:
        container.audit_service.write(
            actor=audit_actor(identity, request),
            action=action,
            target_type="instance",
            target_ids=target_ids,
            params=params,
            before_state=before_state,
            result=result,
            result_detail=detail,
            request_id=request_id_of(request),
        )
    except Exception:  # pragma: no cover - audit must not break mutations
        logger.exception("instance_audit_failed")


def _health_payload(container: AppContainer, target: dict[str, Any]) -> dict[str, Any]:
    snapshot = container.repos.targets.latest_health(int(target["id"]))
    return instance_health_payload(target, snapshot)


async def _initial_health_check(
    container: AppContainer, target: dict[str, Any]
) -> dict[str, Any]:
    """Refresh health immediately for a newly-enabled instance.

    A failed probe must never fail the CRUD call; the snapshot (or its absence)
    simply reflects the live result.  Returns the refreshed target row.
    """
    if not bool(int(target.get("enabled") or 0)):
        return target
    poller = container.health_poller
    if poller is None:
        return target
    try:
        await poller.check_target(int(target["id"]))
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning(
            "instance_initial_health_check_failed",
            extra={"target_id": target.get("id"), "error": type(exc).__name__},
        )
        return target
    refreshed = container.repos.targets.get(int(target["id"]))
    return refreshed or target


@router.get("/instances")
async def list_instances(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    return {
        "items": instances_payload(container),
        "as_of": console_iso(utc_now()),
        "freshness": {
            "tier": "T0",
            "lag_seconds": 0,
            "as_of": console_iso(utc_now()),
        },
        "degraded": container.is_degraded(),
    }


@router.get("/instances/{target_id}")
async def get_instance(
    target_id: int,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    target = _target_or_404(container, target_id)
    return _health_payload(container, target)


@router.get("/instances/{target_id}/history")
async def instance_history(
    target_id: int,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    window: Annotated[str, Query()] = "24h",
) -> dict[str, Any]:
    _target_or_404(container, target_id)
    seconds = parse_duration_seconds(window, default_seconds=86400)
    since = console_iso(utc_now() - timedelta(seconds=seconds))
    return {
        "items": instance_history_payload(container, target_id, since=since),
        "as_of": console_iso(utc_now()),
        "freshness": {
            "tier": "T1",
            "lag_seconds": 0,
            "as_of": console_iso(utc_now()),
        },
    }


@router.post("/instances")
async def create_instance(
    request: Request,
    body: InstanceCreateRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=True)
    ),
) -> dict[str, Any]:
    base_url = _validate_base_url(container.settings, body.base_url)
    if container.repos.targets.get_by_name(body.name) is not None:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "实例名称已存在",
            details={"field": "name"},
        )
    try:
        target = container.repos.targets.create(
            body.name,
            base_url,
            enabled=body.enabled,
            tls_verify=body.tls_verify,
            ca_bundle_path=body.ca_bundle_path,
            created_by=identity.user_id,
        )
    except IntegrityError as exc:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR, "实例名称已存在", details={"field": "name"}
        ) from exc
    refreshed = await _initial_health_check(container, target)
    _audit(
        container,
        identity,
        request,
        action="instance.create",
        target_ids=[int(target["id"])],
        params={"name": body.name, "base_url": base_url, "enabled": body.enabled},
        before_state=None,
        result=AuditResult.SUCCESS,
        detail={"target_id": target["id"]},
    )
    return _health_payload(container, refreshed)


@router.patch("/instances/{target_id}")
async def update_instance(
    target_id: int,
    request: Request,
    body: InstanceUpdateRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=True)
    ),
) -> dict[str, Any]:
    target = _target_or_404(container, target_id)
    fields: dict[str, Any] = body.model_dump(exclude_unset=True)
    if not fields:
        return _health_payload(container, target)
    if "base_url" in fields and fields["base_url"] is not None:
        fields["base_url"] = _validate_base_url(container.settings, str(fields["base_url"]))
    if "name" in fields and fields["name"] is not None:
        existing = container.repos.targets.get_by_name(str(fields["name"]))
        if existing is not None and int(existing["id"]) != target_id:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "实例名称已存在",
                details={"field": "name"},
            )
    before_state = {
        "name": target.get("name"),
        "base_url": target.get("base_url"),
        "enabled": bool(int(target.get("enabled") or 0)),
        "tls_verify": bool(int(target.get("tls_verify") or 0)),
        "ca_bundle_path": target.get("ca_bundle_path"),
    }
    updated = container.repos.targets.update(target_id, **fields)
    if updated is None:
        raise OpsError(ErrorCode.NOT_FOUND, "实例不存在")
    refreshed = await _initial_health_check(container, updated)
    _audit(
        container,
        identity,
        request,
        action="instance.update",
        target_ids=[target_id],
        params={"fields": sorted(fields)},
        before_state=before_state,
        result=AuditResult.SUCCESS,
        detail={"target_id": target_id},
    )
    return _health_payload(container, refreshed)


@router.delete("/instances/{target_id}")
async def delete_instance(
    target_id: int,
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=True)
    ),
) -> dict[str, Any]:
    target = _target_or_404(container, target_id)
    before_state = {
        "name": target.get("name"),
        "base_url": target.get("base_url"),
    }
    deleted = container.repos.targets.delete(target_id)
    _audit(
        container,
        identity,
        request,
        action="instance.delete",
        target_ids=[target_id],
        params={},
        before_state=before_state,
        result=AuditResult.SUCCESS if deleted else AuditResult.FAILURE,
        detail={"deleted": deleted},
    )
    return {"ok": deleted}


@router.post("/instances/check-all")
async def check_all_instances(
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.MUTATE_JOB, mutation=True)),
) -> dict[str, Any]:
    """Run one live health check for every enabled sqlfluff-service instance."""
    poller = container.health_poller
    if poller is None:
        raise OpsError(ErrorCode.UPSTREAM_UNREACHABLE, "上游服务未配置")
    result = AuditResult.FAILURE
    detail: Any = None
    try:
        checks = await poller.check_all()
        by_status: dict[str, int] = {}
        for check in checks:
            status = str(check.get("overall_status") or "unreachable")
            by_status[status] = by_status.get(status, 0) + 1
        result = AuditResult.SUCCESS
        detail = {"checked": len(checks), "by_status": by_status}
        return {
            "items": checks,
            "checked": len(checks),
            "by_status": by_status,
            "as_of": console_iso(utc_now()),
        }
    except OpsError as exc:
        detail = {"code": exc.code.value, "message": exc.message}
        raise
    finally:
        _audit(
            container,
            identity,
            request,
            action="instance.check-all",
            target_ids=[],
            params={},
            before_state=None,
            result=result,
            detail=detail,
        )


@router.post("/instances/{target_id}/check")
async def check_instance(
    target_id: int,
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.MUTATE_JOB, mutation=True)),
) -> dict[str, Any]:
    target = _target_or_404(container, target_id)
    poller = container.health_poller
    if poller is None:
        raise OpsError(ErrorCode.UPSTREAM_UNREACHABLE, "上游服务未配置")
    result = AuditResult.FAILURE
    detail: Any = None
    payload: dict[str, Any] | None = None
    try:
        check = await poller.check_target(target_id)
        payload = _health_payload(container, target)
        result = AuditResult.SUCCESS
        detail = {
            "overall_status": check.get("overall_status"),
            "http_status": check.get("http_status"),
            "response_ms": check.get("response_ms"),
        }
        return payload
    except OpsError as exc:
        detail = {"code": exc.code.value, "message": exc.message}
        raise
    finally:
        _audit(
            container,
            identity,
            request,
            action="instance.check",
            target_ids=[target_id],
            params={"name": target.get("name")},
            before_state=None,
            result=result,
            detail=detail,
        )


__all__ = ["router"]
