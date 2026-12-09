"""Failure triage, summary, retry preflight and guarded retry (§4.3, §4.6)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ...api.security import client_ip
from ...constants import RETRY_BATCH_LIMIT
from ...domain.enums import Permission
from ...errors import ErrorCode, OpsError
from ...services import failure_service
from ...services.auth_service import AuthIdentity
from ..deps import (
    AppContainer,
    get_container,
    list_response,
    parse_window_days,
    request_id_of,
    require_perm,
    source_bounds,
    source_clock,
    validate_page,
    validate_page_size,
)

router = APIRouter(tags=["failures"])


class RetryPreflightRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_ids: list[str] = Field(default_factory=list)


class RetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_ids: list[str] = Field(default_factory=list)
    operation_id: str
    confirm: bool = False


@router.get("/failures")
async def list_failures(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    failure_class: Annotated[list[str] | None, Query()] = None,
    job_id: Annotated[str | None, Query()] = None,
    product_name: Annotated[str | None, Query()] = None,
    user_id: Annotated[str | None, Query()] = None,
    dialect: Annotated[str | None, Query()] = None,
    created_from: Annotated[str | None, Query()] = None,
    created_to: Annotated[str | None, Query()] = None,
    retryable_only: Annotated[bool, Query()] = False,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 50,
) -> dict[str, Any]:
    page = validate_page(page)
    page_size = validate_page_size(page_size)
    start, end = source_bounds(
        created_from, created_to, clock=source_clock(container)
    )
    items, total = failure_service.list_failures(
        container,
        failure_classes=failure_class or None,
        job_id=job_id or None,
        product_name=product_name or None,
        user_id=user_id or None,
        dialect=dialect or None,
        created_from=start,
        created_to=end,
        retryable_only=retryable_only,
        page=page,
        page_size=page_size,
    )
    return list_response(
        items, page=page, page_size=page_size, total=total, container=container, tier="T1"
    )


@router.get("/failures/summary")
async def failure_summary(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    window: Annotated[str, Query()] = "7d",
) -> dict[str, Any]:
    _label, days = parse_window_days(window)
    created_from, created_to = failure_service.failure_window_bounds(
        days, clock=source_clock(container)
    )
    return failure_service.failure_summary(
        container, created_from=created_from, created_to=created_to
    )


@router.post("/failures/retry/preflight")
async def retry_preflight(
    body: RetryPreflightRequest,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(
        require_perm(Permission.MUTATE_TASK, mutation=False)
    ),
) -> dict[str, Any]:
    if len(body.task_ids) > RETRY_BATCH_LIMIT:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            f"一次最多重试 {RETRY_BATCH_LIMIT} 个任务",
            details={"field": "task_ids", "max": RETRY_BATCH_LIMIT},
        )
    return failure_service.retry_preflight(container, body.task_ids)


@router.post("/failures/retry")
async def retry_failures(
    body: RetryRequest,
    request: Request,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.MUTATE_TASK)),
) -> dict[str, Any]:
    return await failure_service.retry_failures(
        container,
        identity,
        task_ids=body.task_ids,
        operation_id=body.operation_id,
        confirm=body.confirm,
        request_id=request_id_of(request),
        ip=client_ip(request),
    )


__all__ = ["router"]
