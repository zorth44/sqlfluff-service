"""User administration (§4.3): CRUD, role/active changes and password reset."""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ...domain.enums import AuditResult, Permission, Role
from ...errors import ErrorCode, OpsError
from ...services.auth_service import AuthIdentity, public_user
from ..deps import (
    AppContainer,
    audit_actor,
    get_container,
    list_response,
    request_id_of,
    require_perm,
    validate_page,
    validate_page_size,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["users"])


class CreateUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=128)
    display_name: str = Field(default="", max_length=255)
    password: str = Field(min_length=1, max_length=1024)
    role: Role = Role.VIEWER


class UpdateUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, max_length=255)
    role: Role | None = None
    is_active: bool | None = None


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
            target_type="user",
            target_ids=target_ids,
            params=params,
            before_state=before_state,
            result=result,
            result_detail=detail,
            request_id=request_id_of(request),
        )
    except Exception:  # pragma: no cover
        logger.exception("user_audit_failed")


def _user_or_404(container: AppContainer, user_id: int) -> dict[str, Any]:
    row = container.repos.users.get_by_id(user_id)
    if row is None:
        raise OpsError(ErrorCode.NOT_FOUND, "用户不存在")
    return row


def _guard_last_admin(container: AppContainer, row: dict[str, Any], *, final_role: str, final_active: bool) -> None:
    was_active_admin = str(row.get("role")) == Role.ADMIN.value and bool(
        int(row.get("is_active") or 0)
    )
    stays_active_admin = final_role == Role.ADMIN.value and final_active
    if (
        was_active_admin
        and not stays_active_admin
        and container.repos.users.count_active_admins() <= 1
    ):
        raise OpsError(ErrorCode.VALIDATION_ERROR, "不能移除最后一个管理员")


@router.get("/users")
async def list_users(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.ADMIN_USERS)),
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 50,
    role: Annotated[str | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
    text: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    page = validate_page(page)
    page_size = validate_page_size(page_size)
    if role is not None:
        try:
            Role(role)
        except ValueError as exc:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR, "角色无效", details={"field": "role"}
            ) from exc
    rows = container.repos.users.list(limit=10_000)
    filtered = rows
    if role is not None:
        filtered = [row for row in filtered if str(row.get("role")) == role]
    if is_active is not None:
        filtered = [
            row for row in filtered if bool(int(row.get("is_active") or 0)) is is_active
        ]
    if text:
        needle = text.strip().lower()
        filtered = [
            row
            for row in filtered
            if needle in str(row.get("username") or "").lower()
            or needle in str(row.get("display_name") or "").lower()
        ]
    total = len(filtered)
    start = (page - 1) * page_size
    page_rows = filtered[start : start + page_size]
    return list_response(
        [public_user(row) for row in page_rows],
        page=page,
        page_size=page_size,
        total=total,
        container=container,
        tier="T3",
    )


@router.post("/users")
async def create_user(
    request: Request,
    body: CreateUserRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_USERS, mutation=True)
    ),
) -> dict[str, Any]:
    user = container.auth_service.create_user(
        body.username,
        body.password,
        role=body.role,
        display_name=body.display_name,
        must_change_password=True,
    )
    _audit(
        container,
        identity,
        request,
        action="user.create",
        target_ids=[user.get("id")],
        params={"username": body.username, "role": body.role.value},
        before_state=None,
        result=AuditResult.SUCCESS,
        detail={"user_id": user.get("id")},
    )
    return user


@router.patch("/users/{user_id}")
async def update_user(
    user_id: int,
    request: Request,
    body: UpdateUserRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_USERS, mutation=True)
    ),
) -> dict[str, Any]:
    row = _user_or_404(container, user_id)
    before_state = public_user(row)
    final_role = body.role.value if body.role is not None else str(row.get("role"))
    final_active = (
        body.is_active
        if body.is_active is not None
        else bool(int(row.get("is_active") or 0))
    )
    _guard_last_admin(container, row, final_role=final_role, final_active=final_active)
    updated = row
    if body.display_name is not None:
        refreshed = container.repos.users.update(user_id, display_name=body.display_name)
        if refreshed is not None:
            updated = refreshed
    if body.role is not None:
        updated = container.repos.users.update(user_id, role=body.role.value) or updated
    if body.is_active is not None:
        updated = (
            container.repos.users.update(
                user_id, is_active=1 if body.is_active else 0
            )
            or updated
        )
        if not body.is_active:
            container.repos.sessions.delete_for_user(user_id)
    _audit(
        container,
        identity,
        request,
        action="user.update",
        target_ids=[user_id],
        params={
            "fields": sorted(body.model_dump(exclude_unset=True)),
            "role": final_role,
            "is_active": final_active,
        },
        before_state=before_state,
        result=AuditResult.SUCCESS,
        detail={"user_id": user_id},
    )
    return public_user(updated)


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: int,
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_USERS, mutation=True)
    ),
) -> dict[str, Any]:
    row = _user_or_404(container, user_id)
    if identity.user_id is not None and identity.user_id == user_id:
        raise OpsError(ErrorCode.VALIDATION_ERROR, "不能删除当前登录用户")
    if (
        str(row.get("role")) == Role.ADMIN.value
        and bool(int(row.get("is_active") or 0))
        and container.repos.users.count_active_admins() <= 1
    ):
        raise OpsError(ErrorCode.VALIDATION_ERROR, "不能删除最后一个管理员")
    before_state = public_user(row)
    deleted = container.repos.users.delete(user_id)
    _audit(
        container,
        identity,
        request,
        action="user.delete",
        target_ids=[user_id],
        params={},
        before_state=before_state,
        result=AuditResult.SUCCESS if deleted else AuditResult.FAILURE,
        detail={"deleted": deleted},
    )
    return {"ok": deleted}


@router.post("/users/{user_id}/reset-password")
async def reset_password(
    user_id: int,
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.ADMIN_USERS, mutation=True)
    ),
) -> dict[str, Any]:
    _user_or_404(container, user_id)
    password, user = container.auth_service.reset_password(user_id)
    _audit(
        container,
        identity,
        request,
        action="user.reset_password",
        target_ids=[user_id],
        params={},
        before_state=None,
        result=AuditResult.SUCCESS,
        detail={"user_id": user_id},
    )
    return {"user_id": user_id, "password": password}


__all__ = ["router"]
