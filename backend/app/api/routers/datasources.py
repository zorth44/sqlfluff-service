"""Hot-swappable datasource management endpoints (§ dynamic source upgrade)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from ...domain.enums import AuditResult, Permission
from ...errors import ErrorCode, OpsError
from ...services.auth_service import AuthIdentity
from ...services.datasource_service import (
    build_datasource_url,
    datasource_public,
)
from ..deps import (
    AppContainer,
    audit_actor,
    get_container,
    request_id_of,
    require_perm,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["datasources"])


class DatasourceTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    datasource_id: int | None = None
    db_type: str | None = None
    host: str | None = None
    port: int | None = None
    username: str | None = None
    password: str | None = None
    database_name: str | None = None
    raw_url: str | None = None


class DatasourceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=255)
    db_type: str = "mysql"
    host: str | None = Field(default=None, max_length=1024)
    port: int = Field(default=3306, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, max_length=1024)
    database_name: str | None = Field(default=None, max_length=255)
    raw_url: str | None = Field(default=None, max_length=2048)
    activate: bool = True


class DatasourceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=255)
    db_type: str | None = None
    host: str | None = Field(default=None, max_length=1024)
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, max_length=1024)
    database_name: str | None = Field(default=None, max_length=255)
    raw_url: str | None = Field(default=None, max_length=2048)


def _normalise_name(name: str) -> str:
    value = name.strip()
    if not value:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "数据源名称不能为空",
            details={"field": "name"},
        )
    return value


def _normalise_db_type(value: str | None) -> str:
    db_type = (value or "mysql").strip().lower() or "mysql"
    if db_type not in {"mysql", "mariadb", "sqlite"}:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "数据源类型必须是 mysql 或 sqlite",
            details={"field": "db_type"},
        )
    return "mysql" if db_type == "mariadb" else db_type


def _validate_connection(fields: dict[str, Any]) -> None:
    try:
        build_datasource_url(fields)
    except ValueError as exc:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            str(exc),
            details={"field": "connection"},
        ) from exc


def _active_status(container: AppContainer) -> dict[str, Any]:
    return container.datasource_service.active_status(container)


def _audit(
    container: AppContainer,
    identity: AuthIdentity,
    request: Request,
    *,
    action: str,
    datasource_ids: list[Any],
    params: dict[str, Any],
    before_state: dict[str, Any] | None,
    result: AuditResult,
    detail: Any,
) -> None:
    try:
        container.audit_service.write(
            actor=audit_actor(identity, request),
            action=action,
            target_type="datasource",
            target_ids=datasource_ids,
            params=params,
            before_state=before_state,
            result=result,
            result_detail=detail,
            request_id=request_id_of(request),
        )
    except Exception:  # pragma: no cover - audit must not break mutations
        logger.exception("datasource_audit_failed")


def _safe_params(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": row.get("name"),
        "db_type": row.get("db_type"),
        "host": row.get("host"),
        "port": row.get("port"),
        "username": row.get("username"),
        "database_name": row.get("database_name"),
        "uses_raw_url": bool(row.get("raw_url")),
        "masked_url": datasource_public(row).get("masked_url"),
    }


def _datasource_or_404(container: AppContainer, datasource_id: int) -> dict[str, Any]:
    row = container.repos.datasources.get(int(datasource_id))
    if row is None:
        raise OpsError(ErrorCode.NOT_FOUND, "数据源不存在")
    return row


def _reload_payload(reload: dict[str, Any] | None) -> dict[str, Any] | None:
    if reload is None:
        return None
    return {
        "reloaded": reload.get("reloaded"),
        "configured": reload.get("configured"),
        "available": reload.get("available"),
        "dialect": reload.get("dialect"),
        "error": reload.get("error"),
        "cleared": reload.get("cleared"),
    }


@router.get("/datasources")
async def list_datasources(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    rows = container.repos.datasources.list_all()
    return {
        "items": [datasource_public(row) for row in rows],
        "active_status": _active_status(container),
    }


@router.post("/datasources/test")
async def test_datasource(
    request: Request,
    body: DatasourceTestRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=False)
    ),
) -> dict[str, Any]:
    result = await container.datasource_service.test_connection(
        body.model_dump(exclude_unset=True)
    )
    _audit(
        container,
        identity,
        request,
        action="datasource.test",
        datasource_ids=[body.datasource_id] if body.datasource_id else [],
        params={
            "datasource_id": body.datasource_id,
            "db_type": body.db_type,
            "host": body.host,
            "database_name": body.database_name,
            "uses_raw_url": bool(body.raw_url),
        },
        before_state=None,
        result=AuditResult.SUCCESS if result.get("ok") else AuditResult.FAILURE,
        detail={
            "ok": result.get("ok"),
            "dialect": result.get("dialect"),
            "server_version": result.get("server_version"),
            "missing_tables": result.get("missing_tables"),
        },
    )
    return result


@router.post("/datasources")
async def create_datasource(
    request: Request,
    body: DatasourceCreateRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=True)
    ),
) -> dict[str, Any]:
    name = _normalise_name(body.name)
    db_type = _normalise_db_type(body.db_type)
    if container.repos.datasources.get_by_name(name) is not None:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "数据源名称已存在",
            details={"field": "name"},
        )
    fields: dict[str, Any] = {
        "db_type": db_type,
        "host": body.host,
        "port": body.port,
        "username": body.username,
        "password": body.password,
        "database_name": body.database_name,
        "raw_url": body.raw_url,
    }
    _validate_connection({"name": name, **fields})
    try:
        row = container.repos.datasources.create(name, **fields)
    except IntegrityError as exc:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "数据源名称已存在",
            details={"field": "name"},
        ) from exc

    reload: dict[str, Any] | None = None
    if body.activate:
        activated = container.repos.datasources.set_active(int(row["id"])) or row
        reload = await container.datasource_service.hot_reload_source(
            container, activated
        )
        row = container.repos.datasources.get(int(row["id"])) or activated

    _audit(
        container,
        identity,
        request,
        action="datasource.create",
        datasource_ids=[row["id"]],
        params={**_safe_params(row), "activate": body.activate},
        before_state=None,
        result=AuditResult.SUCCESS,
        detail={"reload": _reload_payload(reload)},
    )
    return {
        "item": datasource_public(row),
        "active_status": _active_status(container),
        "reload": _reload_payload(reload),
    }


@router.patch("/datasources/{datasource_id}")
async def update_datasource(
    datasource_id: int,
    request: Request,
    body: DatasourceUpdateRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=True)
    ),
) -> dict[str, Any]:
    row = _datasource_or_404(container, datasource_id)
    changes = body.model_dump(exclude_unset=True)

    # A blank password in the form means "keep the stored password".
    if "password" in changes and (
        changes["password"] is None or str(changes["password"]) == ""
    ):
        changes.pop("password")
    if "name" in changes and changes["name"] is not None:
        changes["name"] = _normalise_name(str(changes["name"]))
        existing = container.repos.datasources.get_by_name(str(changes["name"]))
        if existing is not None and int(existing["id"]) != datasource_id:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "数据源名称已存在",
                details={"field": "name"},
            )
    if "db_type" in changes:
        changes["db_type"] = _normalise_db_type(changes.get("db_type"))

    if changes:
        candidate = dict(row)
        candidate.update(changes)
        _validate_connection(candidate)

    updated = container.repos.datasources.update(datasource_id, **changes) if changes else row
    if updated is None:  # pragma: no cover - row existed above
        raise OpsError(ErrorCode.NOT_FOUND, "数据源不存在")

    reload: dict[str, Any] | None = None
    if bool(int(updated.get("is_active") or 0)):
        reload = await container.datasource_service.hot_reload_source(
            container, updated
        )
        updated = container.repos.datasources.get(datasource_id) or updated

    _audit(
        container,
        identity,
        request,
        action="datasource.update",
        datasource_ids=[datasource_id],
        params={"fields": sorted(changes), "after": _safe_params(updated)},
        before_state=_safe_params(row),
        result=AuditResult.SUCCESS,
        detail={"reload": _reload_payload(reload)},
    )
    return {
        "item": datasource_public(updated),
        "active_status": _active_status(container),
        "reload": _reload_payload(reload),
    }


@router.delete("/datasources/{datasource_id}")
async def delete_datasource(
    datasource_id: int,
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=True)
    ),
) -> dict[str, Any]:
    row = _datasource_or_404(container, datasource_id)
    was_active = bool(int(row.get("is_active") or 0))
    deleted = container.repos.datasources.delete(datasource_id)
    if deleted and was_active:
        await asyncio.to_thread(
            container.datasource_service.clear_active_source, container
        )
    _audit(
        container,
        identity,
        request,
        action="datasource.delete",
        datasource_ids=[datasource_id],
        params={"active": was_active},
        before_state=_safe_params(row),
        result=AuditResult.SUCCESS if deleted else AuditResult.FAILURE,
        detail={"deleted": deleted, "was_active": was_active},
    )
    return {
        "ok": deleted,
        "active_status": _active_status(container),
    }


@router.post("/datasources/{datasource_id}/activate")
async def activate_datasource(
    datasource_id: int,
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_INSTANCES, mutation=True)
    ),
) -> dict[str, Any]:
    row = _datasource_or_404(container, datasource_id)
    activated = container.repos.datasources.set_active(datasource_id) or row
    reload = await container.datasource_service.hot_reload_source(
        container, activated
    )
    _audit(
        container,
        identity,
        request,
        action="datasource.activate",
        datasource_ids=[datasource_id],
        params=_safe_params(activated),
        before_state=None,
        result=AuditResult.SUCCESS if reload.get("configured") else AuditResult.FAILURE,
        detail={"reload": _reload_payload(reload)},
    )
    return {
        "item": datasource_public(activated),
        "active_status": _active_status(container),
        "reload": _reload_payload(reload),
    }


__all__ = ["router"]
