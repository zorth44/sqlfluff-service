"""Job grid, T0 detail, tasks, timeline, violations, exports, diff and cancel (§4.3)."""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict

from ...api.responses import freshness_payload
from ...api.security import client_ip
from ...clock import console_iso, utc_now
from ...domain.enums import JobStatus, Permission, SubmissionType
from ...errors import ErrorCode, OpsError
from ...services import export_service, job_service
from ...services.auth_service import AuthIdentity
from ..deps import (
    AppContainer,
    cursor_envelope,
    db_now,
    freshness_for,
    get_container,
    list_response,
    request_id_of,
    require_perm,
    source_bounds,
    source_clock,
    validate_page,
    validate_page_size,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["jobs"])

_SORTS = frozenset(
    {"created_at", "updated_at", "blocking", "violations", "tasks", "failure_rate"}
)


class CancelJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_job_id: str
    expected_status: JobStatus
    operation_id: str


def _statuses(values: list[str] | None) -> list[str] | None:
    if not values:
        return None
    allowed = {status.value for status in JobStatus}
    invalid = [value for value in values if value not in allowed]
    if invalid:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "status 无效",
            details={"field": "status", "invalid": invalid},
        )
    return values


def _submission_type(value: str | None) -> str | None:
    if value is None:
        return None
    allowed = {item.value for item in SubmissionType}
    if value not in allowed:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "submission_type 无效",
            details={"field": "submission_type"},
        )
    return value


def _job_filters(
    container: AppContainer,
    *,
    status: list[str] | None,
    submission_type: str | None,
    dialect: str | None,
    product_name: str | None,
    user_id: str | None,
    boc_batch_number: str | None,
    boc_task_number: str | None,
    text: str | None,
    created_from: str | None,
    created_to: str | None,
    only_problematic: bool,
    sort: str,
    order: str,
) -> dict[str, Any]:
    if sort not in _SORTS:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR, "sort 无效", details={"field": "sort"}
        )
    if order.lower() not in {"asc", "desc"}:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR, "order 无效", details={"field": "order"}
        )
    start, end = source_bounds(
        created_from, created_to, clock=source_clock(container)
    )
    return {
        "statuses": _statuses(status),
        "submission_type": _submission_type(submission_type),
        "dialect": dialect or None,
        "product_name": product_name or None,
        "user_id": user_id or None,
        "boc_batch_number": boc_batch_number or None,
        "boc_task_number": boc_task_number or None,
        "text": text or None,
        "created_from": start,
        "created_to": end,
        "only_problematic": bool(only_problematic),
        "sort": sort,
        "order": order.lower(),
    }


@router.get("/jobs")
async def list_jobs(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    status: Annotated[list[str] | None, Query()] = None,
    submission_type: Annotated[str | None, Query()] = None,
    dialect: Annotated[str | None, Query()] = None,
    product_name: Annotated[str | None, Query()] = None,
    user_id: Annotated[str | None, Query()] = None,
    boc_batch_number: Annotated[str | None, Query()] = None,
    boc_task_number: Annotated[str | None, Query()] = None,
    text: Annotated[str | None, Query()] = None,
    created_from: Annotated[str | None, Query()] = None,
    created_to: Annotated[str | None, Query()] = None,
    only_problematic: Annotated[bool, Query()] = False,
    sort: Annotated[str, Query()] = "created_at",
    order: Annotated[str, Query()] = "desc",
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 50,
) -> dict[str, Any]:
    page = validate_page(page)
    page_size = validate_page_size(page_size)
    filters = _job_filters(
        container,
        status=status,
        submission_type=submission_type,
        dialect=dialect,
        product_name=product_name,
        user_id=user_id,
        boc_batch_number=boc_batch_number,
        boc_task_number=boc_task_number,
        text=text,
        created_from=created_from,
        created_to=created_to,
        only_problematic=only_problematic,
        sort=sort,
        order=order,
    )
    items, total = job_service.list_job_summaries(
        container, db_now=db_now(container), page=page, page_size=page_size, **filters
    )
    return list_response(
        items, page=page, page_size=page_size, total=total, container=container, tier="T1"
    )


@router.get("/jobs/export.csv")
async def export_jobs_csv(
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    status: Annotated[list[str] | None, Query()] = None,
    submission_type: Annotated[str | None, Query()] = None,
    dialect: Annotated[str | None, Query()] = None,
    product_name: Annotated[str | None, Query()] = None,
    user_id: Annotated[str | None, Query()] = None,
    boc_batch_number: Annotated[str | None, Query()] = None,
    boc_task_number: Annotated[str | None, Query()] = None,
    text: Annotated[str | None, Query()] = None,
    created_from: Annotated[str | None, Query()] = None,
    created_to: Annotated[str | None, Query()] = None,
    only_problematic: Annotated[bool, Query()] = False,
    sort: Annotated[str, Query()] = "created_at",
    order: Annotated[str, Query()] = "desc",
) -> StreamingResponse:
    filters = _job_filters(
        container,
        status=status,
        submission_type=submission_type,
        dialect=dialect,
        product_name=product_name,
        user_id=user_id,
        boc_batch_number=boc_batch_number,
        boc_task_number=boc_task_number,
        text=text,
        created_from=created_from,
        created_to=created_to,
        only_problematic=only_problematic,
        sort=sort,
        order=order,
    )
    return StreamingResponse(
        export_service.jobs_csv_chunks(container, filters=filters),
        media_type="text/csv; charset=utf-8",
        headers=export_service.csv_download_headers(
            filename="jobs_export.csv", masked=False
        ),
    )


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    payload = job_service.get_job_detail(container, job_id, db_now=db_now(container))
    payload["degraded"] = container.is_degraded()
    return payload


@router.get("/jobs/{job_id}/tasks")
async def get_job_tasks(
    job_id: str,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
    status: Annotated[list[str] | None, Query()] = None,
    failure_class: Annotated[str | None, Query()] = None,
    has_violations: Annotated[bool | None, Query()] = None,
    cursor: Annotated[str | None, Query()] = None,
    page_size: Annotated[int, Query()] = 50,
) -> dict[str, Any]:
    page_size = validate_page_size(page_size)
    items, next_cursor, degraded = job_service.get_job_tasks(
        container,
        job_id,
        statuses=_statuses(status),
        failure_class=failure_class,
        has_violations=has_violations,
        cursor=cursor,
        page_size=page_size,
        db_now=db_now(container),
    )
    return cursor_envelope(
        items,
        next_cursor=next_cursor,
        tier="T0",
        degraded=degraded or container.is_degraded(),
    )


@router.get("/jobs/{job_id}/timeline")
async def get_job_timeline(
    job_id: str,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    detail = job_service.get_job_detail(container, job_id, db_now=db_now(container))
    return {
        "job_id": job_id,
        "timeline": detail["timeline"],
        "as_of": console_iso(utc_now()),
        "freshness": freshness_payload("T1", 0, console_iso(utc_now())),
    }


@router.get("/jobs/{job_id}/statistics")
async def get_job_statistics(
    job_id: str,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    payload = job_service.get_job_statistics(container, job_id)
    freshness = freshness_for(container, "T1")
    payload["as_of"] = freshness["as_of"]
    payload["freshness"] = freshness
    return payload


@router.get("/jobs/{job_id}/violations")
async def get_job_violations(
    job_id: str,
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
    items, next_cursor, degraded = job_service.get_job_violations(
        container,
        job_id,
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


@router.get("/jobs/{job_id}/export.csv")
async def export_job_csv(
    job_id: str,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.READ_CORE)),
) -> StreamingResponse:
    export_service.prepare_job_export(container, job_id)
    can_read = identity.has_permission(Permission.READ_SQL_TEXT)
    return StreamingResponse(
        export_service.job_csv_chunks(
            container, job_id, can_read_sql_text=can_read
        ),
        media_type="text/csv; charset=utf-8",
        headers=export_service.csv_download_headers(
            filename=f"job_{job_id}_report.csv", masked=not can_read
        ),
    )


@router.get("/jobs/{job_id}/export.html")
async def export_job_html(
    job_id: str,
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_SQL_TEXT)),
) -> Response:
    return await export_service.fetch_html_export(container, job_id)


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(
    job_id: str,
    request: Request,
    body: CancelJobRequest,
    container: AppContainer = Depends(get_container),
    identity: AuthIdentity = Depends(require_perm(Permission.MUTATE_JOB)),
) -> dict[str, Any]:
    return await job_service.cancel_job(
        container,
        identity,
        job_id=job_id,
        confirm_job_id=body.confirm_job_id,
        expected_status=body.expected_status.value,
        operation_id=body.operation_id,
        request_id=request_id_of(request),
        ip=client_ip(request),
    )


@router.get("/jobs/{job_id}/diff")
async def job_diff(
    job_id: str,
    against: Annotated[str, Query(min_length=1)],
    container: AppContainer = Depends(get_container),
    _identity: Any = Depends(require_perm(Permission.READ_CORE)),
) -> dict[str, Any]:
    return job_service.get_job_diff(container, job_id, against)


__all__ = ["router"]
