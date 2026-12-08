"""Saved views CRUD with owner/shared visibility (§4.3)."""

from __future__ import annotations

import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ...domain.enums import AuditResult, Permission, Role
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

router = APIRouter(tags=["views"])


class SavedViewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    module: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    query: dict[str, Any] = Field(default_factory=dict)
    is_shared: bool = False


class UpdateSavedViewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=128)
    query: dict[str, Any] | None = None
    is_shared: bool | None = None


def _view_payload(row: dict[str, Any]) -> dict[str, Any]:
    query: Any = {}
    raw = row.get("query_json")
    if isinstance(raw, str):
        try:
            query = json.loads(raw)
        except (TypeError, ValueError):
            query = {}
    elif isinstance(raw, (dict, list)):
        query = raw
    return {
        "id": int(row.get("id") or 0),
        "owner_id": row.get("owner_id"),
        "module": str(row.get("module") or ""),
        "name": str(row.get("name") or ""),
        "query": query,
        "is_shared": bool(int(row.get("is_shared") or 0)),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def _view_or_404(container: AppContainer, view_id: int) -> dict[str, Any]:
    row = container.repos.views.get(view_id)
    if row is None:
        raise OpsError(ErrorCode.NOT_FOUND, "视图不存在")
    return row


def _require_owner(identity: AuthIdentity, row: dict[str, Any]) -> None:
    if identity.role is Role.ADMIN:
        return
    if row.get("owner_id") != identity.user_id:
        raise OpsError(ErrorCode.FORBIDDEN, "只能修改自己的视图")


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
            target_type="view",
            target_ids=target_ids,
            params=params,
            before_state=before_state,
            result=result,
            result_detail=detail,
            request_id=request_id_of(request),
        )
    except Exception:  # pragma: no cover
        logger.exception("view_audit_failed")


@router.get("/views")
async def list_views(
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE)),
    module: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    rows = container.repos.views.list_for_user(
        identity.user_id if identity.user_id is not None else -1,
        module=module or None,
        include_shared=True,
        include_all=identity.role is Role.ADMIN,
    )
    return {"items": [_view_payload(row) for row in rows]}


@router.post("/views")
async def create_view(
    request: Request,
    body: SavedViewRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE, mutation=True)),
) -> dict[str, Any]:
    if body.is_shared and identity.role is not Role.ADMIN:
        raise OpsError(ErrorCode.FORBIDDEN, "只有管理员可以共享视图")
    try:
        row = container.repos.views.create(
            identity.user_id,
            body.module,
            body.name,
            json.dumps(body.query, ensure_ascii=False, sort_keys=True, default=str),
            is_shared=body.is_shared,
        )
    except ValueError as exc:
        raise OpsError(ErrorCode.VALIDATION_ERROR, str(exc)) from exc
    _audit(
        container,
        identity,
        request,
        action="view.create",
        target_ids=[int(row["id"])],
        params={"module": body.module, "name": body.name, "is_shared": body.is_shared},
        before_state=None,
        result=AuditResult.SUCCESS,
        detail={"view_id": row["id"]},
    )
    return _view_payload(row)


@router.patch("/views/{view_id}")
async def update_view(
    view_id: int,
    request: Request,
    body: UpdateSavedViewRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE, mutation=True)),
) -> dict[str, Any]:
    row = _view_or_404(container, view_id)
    _require_owner(identity, row)
    if body.is_shared and identity.role is not Role.ADMIN:
        raise OpsError(ErrorCode.FORBIDDEN, "只有管理员可以共享视图")
    fields: dict[str, Any] = {}
    if body.name is not None:
        fields["name"] = body.name
    if body.query is not None:
        fields["query_json"] = json.dumps(
            body.query, ensure_ascii=False, sort_keys=True, default=str
        )
    if body.is_shared is not None:
        fields["is_shared"] = body.is_shared
    if not fields:
        return _view_payload(row)
    before_state = _view_payload(row)
    try:
        updated = container.repos.views.update(view_id, **fields)
    except ValueError as exc:
        raise OpsError(ErrorCode.VALIDATION_ERROR, str(exc)) from exc
    if updated is None:
        raise OpsError(ErrorCode.NOT_FOUND, "视图不存在")
    _audit(
        container,
        identity,
        request,
        action="view.update",
        target_ids=[view_id],
        params={"fields": sorted(fields)},
        before_state=before_state,
        result=AuditResult.SUCCESS,
        detail={"view_id": view_id},
    )
    return _view_payload(updated)


@router.delete("/views/{view_id}")
async def delete_view(
    view_id: int,
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE, mutation=True)),
) -> dict[str, Any]:
    row = _view_or_404(container, view_id)
    _require_owner(identity, row)
    before_state = _view_payload(row)
    deleted = container.repos.views.delete(view_id)
    _audit(
        container,
        identity,
        request,
        action="view.delete",
        target_ids=[view_id],
        params={},
        before_state=before_state,
        result=AuditResult.SUCCESS if deleted else AuditResult.FAILURE,
        detail={"deleted": deleted},
    )
    return {"ok": deleted}


__all__ = ["router"]
