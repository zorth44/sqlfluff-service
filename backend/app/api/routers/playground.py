"""SQL playground proxy with rate limiting and single-concurrency (§4.3, §4.6)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from ...constants import (
    PLAYGROUND_MAX_BYTES,
    PLAYGROUND_RATE_LIMIT,
    PLAYGROUND_RATE_WINDOW_SECONDS,
)
from ...domain.enums import AuditResult, Permission
from ...domain.playground_parser import parse_playground_response
from ...errors import ErrorCode, OpsError
from ...services.auth_service import AuthIdentity
from ..deps import (
    AppContainer,
    audit_actor,
    get_container,
    request_id_of,
    require_perm,
    upstream_target,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["playground"])

_DIALECTS = frozenset({"hive", "gbase8a"})


class PlaygroundRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql_content: str = Field(min_length=1)
    dialect: str = Field(min_length=1, max_length=32)


@router.post("/playground/check")
async def playground_check(
    request: Request,
    body: PlaygroundRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(
        require_perm(Permission.TOOLS_PLAYGROUND, mutation=True)
    ),
) -> dict[str, Any]:
    settings = container.settings
    if not settings.playground_enabled:
        raise OpsError(ErrorCode.FORBIDDEN, "SQL 演练场已禁用")
    dialect = body.dialect.strip().lower()
    if dialect not in _DIALECTS:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "dialect 必须是 hive 或 gbase8a",
            details={"field": "dialect"},
        )
    size = len(body.sql_content.encode("utf-8"))
    if size > PLAYGROUND_MAX_BYTES:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "SQL 内容超过 1 MiB 上限",
            details={"field": "sql_content", "max_bytes": PLAYGROUND_MAX_BYTES},
        )
    result_status = AuditResult.FAILURE
    detail: Any = None
    response_payload: dict[str, Any] | None = None
    try:
        container.rate_limiter.check_or_raise(
            f"playground:{identity.user_id or identity.username}",
            limit=PLAYGROUND_RATE_LIMIT,
            window_seconds=PLAYGROUND_RATE_WINDOW_SECONDS,
            message="演练场请求过于频繁，请稍后再试",
        )
        if container.playground_lock.locked():
            raise OpsError(ErrorCode.PLAYGROUND_BUSY)
        async with container.playground_lock:
            client = container.upstream_client
            if client is None:
                raise OpsError(ErrorCode.UPSTREAM_UNREACHABLE, "上游服务未配置")
            target = upstream_target(container)
            upstream = await client.sql_check(target, body.sql_content, dialect)
        if upstream.error_code is not None or not upstream.ok:
            raise OpsError(
                upstream.error_code or ErrorCode.UPSTREAM_ERROR,
                upstream.error or "SQL 检查失败",
            )
        parsed = parse_playground_response(
            upstream.violations or [],
            dialect=dialect,
            elapsed_ms=upstream.elapsed_ms,
        )
        response_payload = parsed.to_dict()
        result_status = AuditResult.SUCCESS
        detail = {
            "dialect": dialect,
            "bytes": size,
            "line_count": response_payload.get("line_count"),
            "warnings": len(response_payload.get("parse_warnings") or []),
        }
        return response_payload
    except OpsError as exc:
        result_status = (
            AuditResult.BLOCKED
            if exc.code
            in {
                ErrorCode.RATE_LIMITED,
                ErrorCode.PLAYGROUND_BUSY,
                ErrorCode.FORBIDDEN,
                ErrorCode.MUTATIONS_DISABLED,
                ErrorCode.VALIDATION_ERROR,
            }
            else AuditResult.FAILURE
        )
        detail = {"code": exc.code.value, "message": exc.message, "dialect": dialect}
        raise
    finally:
        try:
            container.audit_service.write(
                actor=audit_actor(identity, request),
                action="playground.check",
                target_type="playground",
                target_ids=[],
                params={"dialect": dialect, "bytes": size},
                result=result_status,
                result_detail=detail,
                request_id=request_id_of(request),
            )
        except Exception:  # pragma: no cover
            logger.exception("playground_audit_failed")


__all__ = ["router"]
