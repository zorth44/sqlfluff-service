"""Typed error codes, the canonical error envelope and FastAPI handlers (§4.1)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from enum import StrEnum
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .logging import format_current_exception_redacted, get_request_id, redact

logger = logging.getLogger(__name__)


class ErrorCode(StrEnum):
    AUTH_REQUIRED = "AUTH_REQUIRED"
    AUTH_INVALID = "AUTH_INVALID"
    FORBIDDEN = "FORBIDDEN"
    CSRF_INVALID = "CSRF_INVALID"
    RATE_LIMITED = "RATE_LIMITED"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    MUTATIONS_DISABLED = "MUTATIONS_DISABLED"
    CONFLICT_STATE_CHANGED = "CONFLICT_STATE_CHANGED"
    IDEMPOTENCY_REPLAY = "IDEMPOTENCY_REPLAY"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    SOURCE_TIMEOUT = "SOURCE_TIMEOUT"
    SOURCE_BUDGET_EXCEEDED = "SOURCE_BUDGET_EXCEEDED"
    DEGRADED_READ_MODEL_ONLY = "DEGRADED_READ_MODEL_ONLY"
    UPSTREAM_UNREACHABLE = "UPSTREAM_UNREACHABLE"
    UPSTREAM_TIMEOUT = "UPSTREAM_TIMEOUT"
    UPSTREAM_ERROR = "UPSTREAM_ERROR"
    UPSTREAM_BAD_RESPONSE = "UPSTREAM_BAD_RESPONSE"
    EXPORT_GENERATION_FAILED = "EXPORT_GENERATION_FAILED"
    EXPORT_TOO_LARGE = "EXPORT_TOO_LARGE"
    TARGET_BLOCKED = "TARGET_BLOCKED"
    PLAYGROUND_BUSY = "PLAYGROUND_BUSY"
    INTERNAL = "INTERNAL"


ERROR_STATUS: dict[ErrorCode, int] = {
    ErrorCode.AUTH_REQUIRED: 401,
    ErrorCode.AUTH_INVALID: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.CSRF_INVALID: 403,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.VALIDATION_ERROR: 422,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.MUTATIONS_DISABLED: 403,
    ErrorCode.CONFLICT_STATE_CHANGED: 409,
    ErrorCode.IDEMPOTENCY_REPLAY: 409,
    ErrorCode.SOURCE_UNAVAILABLE: 503,
    ErrorCode.SOURCE_TIMEOUT: 504,
    ErrorCode.SOURCE_BUDGET_EXCEEDED: 503,
    ErrorCode.DEGRADED_READ_MODEL_ONLY: 503,
    ErrorCode.UPSTREAM_UNREACHABLE: 502,
    ErrorCode.UPSTREAM_TIMEOUT: 504,
    ErrorCode.UPSTREAM_ERROR: 502,
    ErrorCode.UPSTREAM_BAD_RESPONSE: 502,
    ErrorCode.EXPORT_GENERATION_FAILED: 502,
    ErrorCode.EXPORT_TOO_LARGE: 409,
    ErrorCode.TARGET_BLOCKED: 403,
    ErrorCode.PLAYGROUND_BUSY: 429,
    ErrorCode.INTERNAL: 500,
}

ERROR_MESSAGES: dict[ErrorCode, str] = {
    ErrorCode.AUTH_REQUIRED: "请先登录",
    ErrorCode.AUTH_INVALID: "用户名或密码错误",
    ErrorCode.FORBIDDEN: "权限不足",
    ErrorCode.CSRF_INVALID: "CSRF 校验失败，请刷新页面后重试",
    ErrorCode.RATE_LIMITED: "操作过于频繁，请稍后重试",
    ErrorCode.VALIDATION_ERROR: "请求参数无效",
    ErrorCode.NOT_FOUND: "资源不存在",
    ErrorCode.MUTATIONS_DISABLED: "变更操作已禁用",
    ErrorCode.CONFLICT_STATE_CHANGED: "任务状态已变化，请刷新后重试",
    ErrorCode.IDEMPOTENCY_REPLAY: "操作已执行，返回已存储的结果",
    ErrorCode.SOURCE_UNAVAILABLE: "数据源不可用",
    ErrorCode.SOURCE_TIMEOUT: "数据源查询超时",
    ErrorCode.SOURCE_BUDGET_EXCEEDED: "数据源查询超出预算",
    ErrorCode.DEGRADED_READ_MODEL_ONLY: "数据源不可用，仅可访问最近一次同步数据",
    ErrorCode.UPSTREAM_UNREACHABLE: "服务不可达",
    ErrorCode.UPSTREAM_TIMEOUT: "服务响应超时",
    ErrorCode.UPSTREAM_ERROR: "服务返回错误",
    ErrorCode.UPSTREAM_BAD_RESPONSE: "服务响应格式异常",
    ErrorCode.EXPORT_GENERATION_FAILED: "导出生成失败",
    ErrorCode.EXPORT_TOO_LARGE: "导出数据超过上限",
    ErrorCode.TARGET_BLOCKED: "目标地址被策略拒绝",
    ErrorCode.PLAYGROUND_BUSY: "SQL 演练场繁忙，请稍后重试",
    ErrorCode.INTERNAL: "服务器内部错误",
}


def error_payload(
    code: ErrorCode | str,
    message: str | None = None,
    *,
    request_id: str | None = None,
    details: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        code_enum = ErrorCode(code)
    except ValueError:
        code_enum = ErrorCode.INTERNAL
    return {
        "error": {
            "code": code_enum.value,
            "message": message or ERROR_MESSAGES[code_enum],
            "request_id": request_id or get_request_id() or "",
            "details": jsonable_encoder(dict(details or {})),
        }
    }


class OpsError(Exception):
    """Application error carrying a stable code and safe details."""

    def __init__(
        self,
        code: ErrorCode | str,
        message: str | None = None,
        *,
        status_code: int | None = None,
        details: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        try:
            self.code = ErrorCode(code)
        except ValueError:
            self.code = ErrorCode.INTERNAL
        self.message = message or ERROR_MESSAGES[self.code]
        self.status_code = status_code or ERROR_STATUS[self.code]
        self.details: dict[str, Any] = dict(details or {})
        self.headers: dict[str, str] = dict(headers or {})
        super().__init__(self.message)

    def to_response(self, request_id: str | None = None) -> JSONResponse:
        body = error_payload(self.code, self.message, request_id=request_id, details=self.details)
        return JSONResponse(
            status_code=self.status_code,
            content=body,
            headers={"Cache-Control": "no-store", **self.headers},
        )


def _request_id(request: Request | None) -> str:
    if request is not None:
        state = getattr(request, "state", None)
        if state is not None and getattr(state, "request_id", None):
            return str(state.request_id)
    return get_request_id() or ""


async def ops_error_handler(request: Request, exc: OpsError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(
            exc.code, exc.message, request_id=_request_id(request), details=exc.details
        ),
        headers={"Cache-Control": "no-store", **exc.headers},
    )


_HTTP_CODE_MAP: dict[int, ErrorCode] = {
    400: ErrorCode.VALIDATION_ERROR,
    401: ErrorCode.AUTH_REQUIRED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    409: ErrorCode.CONFLICT_STATE_CHANGED,
    422: ErrorCode.VALIDATION_ERROR,
    429: ErrorCode.RATE_LIMITED,
}


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if exc.status_code >= 500:
        code = ErrorCode.INTERNAL
    else:
        code = _HTTP_CODE_MAP.get(exc.status_code, ErrorCode.VALIDATION_ERROR)
    detail = exc.detail
    if code is ErrorCode.INTERNAL:
        details: dict[str, Any] = {}
        message = ERROR_MESSAGES[ErrorCode.INTERNAL]
        logger.warning(
            "http_exception",
            extra={"status_code": exc.status_code, "detail": redact(str(detail))},
        )
    elif isinstance(detail, Mapping):
        details = dict(detail)
        message = ERROR_MESSAGES[code]
    else:
        details = {}
        message = str(detail) if detail else ERROR_MESSAGES[code]
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(code, message, request_id=_request_id(request), details=details),
        headers={"Cache-Control": "no-store", **(exc.headers or {})},
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Never echo ``input`` values: a login payload contains a password (I10).
    errors = [
        {
            "loc": list(err.get("loc", ())),
            "msg": err.get("msg", ""),
            "type": err.get("type", ""),
        }
        for err in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content=error_payload(
            ErrorCode.VALIDATION_ERROR,
            request_id=_request_id(request),
            details={"errors": errors},
        ),
        headers={"Cache-Control": "no-store"},
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "unhandled_exception: %s",
        format_current_exception_redacted(),
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(
        status_code=500,
        content=error_payload(ErrorCode.INTERNAL, request_id=_request_id(request), details={}),
        headers={"Cache-Control": "no-store"},
    )


def install_error_handlers(app: FastAPI) -> None:
    # Starlette's typing expects ``Exception``; the handlers narrow it safely.
    app.add_exception_handler(OpsError, cast(Any, ops_error_handler))
    app.add_exception_handler(RequestValidationError, cast(Any, validation_exception_handler))
    app.add_exception_handler(StarletteHTTPException, cast(Any, http_exception_handler))
    app.add_exception_handler(Exception, cast(Any, unhandled_exception_handler))


__all__ = [
    "ERROR_MESSAGES",
    "ERROR_STATUS",
    "ErrorCode",
    "OpsError",
    "error_payload",
    "install_error_handlers",
    "unhandled_exception_handler",
]
