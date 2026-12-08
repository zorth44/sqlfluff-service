"""Task detail, task violations and the lint-result proxy (§4.3)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from ...domain.enums import Permission
from ...domain.playground_parser import parse_playground_response
from ...errors import ErrorCode, OpsError
from ...services.auth_service import AuthIdentity
from ...services.job_service import get_task_detail, get_task_violations
from ..deps import (
    AppContainer,
    cursor_envelope,
    db_now,
    get_container,
    require_perm,
    upstream_target,
    validate_page_size,
)

router = APIRouter(tags=["tasks"])


@router.get("/tasks/{task_id}")
async def task_detail(
    task_id: str,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    return get_task_detail(container, task_id, db_now=db_now(container))


@router.get("/tasks/{task_id}/violations")
async def task_violations(
    task_id: str,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE)),
    severity_level: Annotated[list[str] | None, Query()] = None,
    rule_code: Annotated[str | None, Query()] = None,
    include_appealed: Annotated[bool, Query()] = False,
    cursor: Annotated[str | None, Query()] = None,
    page_size: Annotated[int, Query()] = 50,
) -> dict[str, Any]:
    page_size = validate_page_size(page_size)
    can_read = identity.has_permission(Permission.READ_SQL_TEXT)
    items, next_cursor, degraded = get_task_violations(
        container,
        task_id,
        severity_levels=severity_level,
        rule_code=rule_code or None,
        include_appealed=include_appealed,
        cursor=cursor,
        page_size=page_size,
        can_read_sql_text=can_read,
    )
    return cursor_envelope(
        items,
        next_cursor=next_cursor,
        tier="T0",
        degraded=degraded or container.is_degraded(),
        masked=None if can_read else True,
    )


@router.get("/tasks/{task_id}/result/lint")
async def task_lint_result(
    task_id: str,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_SQL_TEXT)),
) -> dict[str, Any]:
    client = container.upstream_client
    if client is None:
        raise OpsError(ErrorCode.UPSTREAM_UNREACHABLE, "上游服务未配置")
    target = upstream_target(container)
    result = await client.task_lint(target, task_id)
    if result.error_code is not None or not result.ok:
        code = result.error_code or ErrorCode.UPSTREAM_ERROR.value
        message = result.error or "读取任务结果失败"
        if code == ErrorCode.NOT_FOUND.value:
            raise OpsError(ErrorCode.NOT_FOUND, message)
        if code == ErrorCode.CONFLICT_STATE_CHANGED.value:
            raise OpsError(ErrorCode.CONFLICT_STATE_CHANGED, message)
        if code == ErrorCode.VALIDATION_ERROR.value:
            raise OpsError(ErrorCode.VALIDATION_ERROR, message)
        raise OpsError(code, message)
    parsed = parse_playground_response(
        {"violations": result.violations or []},
        dialect="",
        elapsed_ms=None,
    )
    payload = parsed.to_dict()
    payload["task_id"] = task_id
    return payload


__all__ = ["router"]
