"""Authentication endpoints (§4.3): login, logout, session, password, activity."""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ...api.security import (
    clear_session_cookies,
    client_ip,
    ensure_csrf_cookie,
    set_session_cookies,
)
from ...domain.enums import AuditResult, Role
from ...errors import ErrorCode, OpsError
from ...services.audit_service import AuditActor
from ...services.auth_service import AuthIdentity, public_user
from ..deps import (
    AppContainer,
    audit_actor,
    get_container,
    get_current_user,
    list_response,
    permissions_for,
    request_id_of,
    verify_csrf,
)
from ._shared import audit_entry_list

logger = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])

_INSECURE_WARNING = "无认证模式已启用，所有操作以管理员身份执行，请勿在生产环境使用。"


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)


def _user_payload(container: AppContainer, identity: AuthIdentity) -> dict[str, Any]:
    if identity.user_id is not None:
        row = container.repos.users.get_by_id(identity.user_id)
        if row is not None:
            return public_user(row)
    return {
        "id": identity.user_id if identity.user_id is not None else 0,
        "username": identity.username,
        "display_name": identity.display_name,
        "role": identity.role.value,
        "is_active": True,
        "must_change_password": identity.must_change_password,
        "auth_source": identity.auth_source,
        "created_at": None,
        "updated_at": None,
        "last_login_at": None,
    }


def _session_payload(
    container: AppContainer,
    identity: AuthIdentity,
    csrf_token: str,
) -> dict[str, Any]:
    auth_mode = identity.auth_mode.value
    warning = _INSECURE_WARNING if auth_mode == "none" else None
    return {
        "user": _user_payload(container, identity),
        "csrf_token": csrf_token,
        "auth_mode": auth_mode,
        "warning": warning,
        "permissions": permissions_for(identity),
    }


def _audit(
    container: AppContainer,
    actor: AuditActor,
    *,
    action: str,
    result: AuditResult,
    detail: Any,
    request: Request,
) -> None:
    try:
        container.audit_service.write(
            actor=actor,
            action=action,
            target_type="session",
            target_ids=[actor.actor_name],
            params={"username": actor.actor_name},
            result=result,
            result_detail=detail,
            request_id=request_id_of(request),
            ip=actor.ip,
        )
    except Exception:  # pragma: no cover - never break auth on audit failure
        logger.exception("auth_audit_failed")


@router.post("/auth/login")
async def login(
    request: Request,
    response: Response,
    body: LoginRequest,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    settings = container.settings
    ip = client_ip(request)
    try:
        result = container.auth_service.login_local(
            body.username,
            body.password,
            ip=ip,
            user_agent=request.headers.get("user-agent"),
        )
    except OpsError as exc:
        _audit(
            container,
            AuditActor(
                actor_id=None,
                actor_name=body.username[:128],
                actor_role=Role.VIEWER.value,
                auth_mode=settings.auth_mode.value,
                ip=ip,
            ),
            action="auth.login",
            result=(
                AuditResult.BLOCKED
                if exc.code is ErrorCode.RATE_LIMITED
                else AuditResult.FAILURE
            ),
            detail={"code": exc.code.value},
            request=request,
        )
        raise
    set_session_cookies(
        response,
        session_token=result.session_token,
        csrf_token=result.csrf_token,
        max_age=result.max_age,
        settings=settings,
    )
    _audit(
        container,
        audit_actor(result.identity, request),
        action="auth.login",
        result=AuditResult.SUCCESS,
        detail={"role": result.identity.role.value},
        request=request,
    )
    return _session_payload(container, result.identity, result.csrf_token)


@router.post("/auth/logout")
async def logout(
    request: Request,
    response: Response,
    identity: AuthIdentity = Depends(verify_csrf),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    token = request.cookies.get(container.settings.session_cookie_name)
    container.auth_service.logout(token)
    clear_session_cookies(response, container.settings)
    _audit(
        container,
        audit_actor(identity, request),
        action="auth.logout",
        result=AuditResult.SUCCESS,
        detail={},
        request=request,
    )
    return {"ok": True}


@router.get("/auth/session")
async def session(
    request: Request,
    response: Response,
    identity: AuthIdentity = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    settings = container.settings
    cookie_token = request.cookies.get(settings.csrf_cookie_name)
    csrf_token = identity.csrf_token or cookie_token
    if csrf_token is None:
        csrf_token = ensure_csrf_cookie(
            response,
            existing=None,
            settings=settings,
            max_age=settings.session_ttl_seconds,
        )
    elif cookie_token != csrf_token:
        response.set_cookie(
            settings.csrf_cookie_name,
            csrf_token,
            max_age=settings.session_ttl_seconds,
            httponly=False,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
    return _session_payload(container, identity, csrf_token)


@router.post("/auth/password")
async def change_password(
    request: Request,
    body: PasswordChangeRequest,
    identity: AuthIdentity = Depends(verify_csrf),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    try:
        container.auth_service.change_password(
            identity,
            current_password=body.current_password,
            new_password=body.new_password,
        )
    except OpsError as exc:
        _audit(
            container,
            audit_actor(identity, request),
            action="auth.password_change",
            result=AuditResult.FAILURE,
            detail={"code": exc.code.value},
            request=request,
        )
        raise
    _audit(
        container,
        audit_actor(identity, request),
        action="auth.password_change",
        result=AuditResult.SUCCESS,
        detail={},
        request=request,
    )
    return {"ok": True}


@router.get("/auth/activity")
async def auth_activity(
    request: Request,
    identity: AuthIdentity = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
    action: Annotated[str | None, Query()] = None,
    result: Annotated[str | None, Query()] = None,
    target_type: Annotated[str | None, Query()] = None,
    created_from: Annotated[str | None, Query()] = None,
    created_to: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    rows, total = container.repos.audit.list_entries(
        action=action,
        actor_id=identity.user_id,
        actor_name=None if identity.user_id is not None else identity.username,
        target_type=target_type,
        result=result,
        created_from=created_from,
        created_to=created_to,
        page=page,
        page_size=page_size,
    )
    return list_response(
        audit_entry_list(rows),
        page=page,
        page_size=page_size,
        total=total,
        container=container,
        tier="T1",
    )


__all__ = ["router"]
