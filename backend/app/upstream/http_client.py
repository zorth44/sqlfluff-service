"""httpx implementation of the upstream ``ServiceClient`` (§4.5, §5.7, §7.3).

Safety properties:

* redirects are never followed (``follow_redirects=False``);
* proxy environment variables are ignored (``trust_env=False``);
* every target URL is SSRF-validated and DNS-pinned per call;
* responses are streamed with a hard byte cap;
* an HTML export that returns HTTP 200 with a JSON body is treated as a
  generation error, never as HTML;
* each call is recorded in ``upstream_call_log`` (target, method, path,
  status, duration, service request id) without credentials.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from ..config import Settings
from ..domain.health_parser import parse_health_response
from ..errors import ErrorCode
from ..logging import get_request_id, redact
from ..store.repos.diagnostics import DiagnosticsRepo
from . import endpoints
from .base import (
    CancelResult,
    ExportResult,
    HealthResult,
    JobDetailResult,
    RetryResult,
    ServiceClient,
    SqlCheckResult,
    TargetRef,
    TaskDetailResult,
    TaskLintResult,
)
from .ssrf import SSRFError, TargetPolicy, validate_target_url

logger = logging.getLogger(__name__)

MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_CSV_BYTES = 50 * 1024 * 1024
MAX_HTML_BYTES = 20 * 1024 * 1024
MAX_HEALTH_BYTES = 256 * 1024
HEALTH_READ_TIMEOUT_S = 15.0


@dataclass(frozen=True, slots=True)
class _RawResponse:
    status: int
    headers: httpx.Headers
    body: bytes
    duration_ms: int
    service_request_id: str | None


@dataclass(frozen=True, slots=True)
class _Failure:
    code: str
    message: str
    http_status: int | None = None


class _TooLarge(Exception):
    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(f"upstream response exceeded {limit} bytes")


class HttpServiceClient(ServiceClient):
    """Fixed-endpoint async HTTP client with SSRF protection."""

    def __init__(
        self,
        settings: Settings,
        *,
        diagnostics: DiagnosticsRepo | None = None,
        policy: TargetPolicy | None = None,
    ) -> None:
        self._settings = settings
        self._diagnostics = diagnostics
        self._policy = policy or TargetPolicy.from_settings(settings)
        self._clients: dict[tuple[bool, str | None], httpx.AsyncClient] = {}
        self._lock = asyncio.Lock()

    # --- client lifetime --------------------------------------------------
    async def _client_for(self, target: TargetRef) -> httpx.AsyncClient:
        key = (bool(target.tls_verify), target.ca_bundle_path)
        async with self._lock:
            client = self._clients.get(key)
            if client is None:
                verify: bool | str = (
                    target.ca_bundle_path
                    if target.ca_bundle_path
                    else bool(target.tls_verify)
                )
                client = httpx.AsyncClient(
                    verify=verify,
                    follow_redirects=False,
                    trust_env=False,
                    timeout=httpx.Timeout(
                        connect=self._settings.upstream_connect_timeout_s,
                        read=self._settings.upstream_read_timeout_s,
                        write=5.0,
                        pool=5.0,
                    ),
                    limits=httpx.Limits(
                        max_connections=20, max_keepalive_connections=10
                    ),
                )
                self._clients[key] = client
            return client

    async def aclose(self) -> None:
        clients = list(self._clients.values())
        self._clients.clear()
        for client in clients:
            try:
                await client.aclose()
            except Exception:
                logger.debug("upstream_client_close_failed")

    # --- request plumbing -------------------------------------------------
    async def _request(
        self,
        target: TargetRef,
        method: str,
        path: str,
        *,
        query: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout_s: float | None = None,
        max_bytes: int = MAX_JSON_BYTES,
    ) -> _RawResponse:
        endpoints.ensure_allowed(method, path)
        pinned = await asyncio.to_thread(
            validate_target_url, target.base_url, self._policy
        )
        client = await self._client_for(target)
        url = pinned.build_url(path, query)
        headers = {"Host": pinned.host_header, "Accept": "application/json"}
        extensions = {"sni_hostname": pinned.hostname} if pinned.is_tls else None
        request = client.build_request(
            method,
            url,
            headers=headers,
            json=json_body,
            timeout=httpx.Timeout(
                connect=self._settings.upstream_connect_timeout_s,
                read=float(timeout_s or self._settings.upstream_read_timeout_s),
                write=5.0,
                pool=5.0,
            ),
            extensions=extensions,
        )
        started = time.perf_counter()
        response: httpx.Response | None = None
        status: int | None = None
        service_request_id: str | None = None
        error: str | None = None
        body_chunks: list[bytes] = []
        try:
            response = await client.send(request, stream=True)
            status = response.status_code
            service_request_id = response.headers.get("X-Request-ID")
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise _TooLarge(max_bytes)
                body_chunks.append(chunk)
        except _TooLarge:
            error = f"response exceeded {max_bytes} bytes"
            raise
        except httpx.TimeoutException as exc:
            error = redact(f"upstream timeout: {type(exc).__name__}")
            raise
        except httpx.TransportError as exc:
            error = redact(f"upstream transport error: {type(exc).__name__}: {exc}")
            raise
        except httpx.HTTPError as exc:
            error = redact(f"upstream HTTP error: {type(exc).__name__}")
            raise
        finally:
            if response is not None:
                with contextlib.suppress(Exception):
                    await response.aclose()
            duration_ms = int((time.perf_counter() - started) * 1000)
            await self._record_call(
                target=target,
                method=method,
                path=endpoints.template_for_path(path),
                status=status,
                duration_ms=duration_ms,
                service_request_id=service_request_id,
                error=error,
            )
        return _RawResponse(
            status=status or 0,
            headers=response.headers if response is not None else httpx.Headers(),
            body=b"".join(body_chunks),
            duration_ms=int((time.perf_counter() - started) * 1000),
            service_request_id=service_request_id,
        )

    async def _record_call(
        self,
        *,
        target: TargetRef,
        method: str,
        path: str,
        status: int | None,
        duration_ms: int,
        service_request_id: str | None,
        error: str | None,
    ) -> None:
        diagnostics = self._diagnostics
        if diagnostics is None:
            return

        def _write() -> None:
            diagnostics.record_upstream_call(
                target_id=target.target_id,
                method=method,
                path=path,
                http_status=status,
                duration_ms=duration_ms,
                service_request_id=service_request_id,
                request_id=get_request_id(),
                error=error,
            )

        try:
            await asyncio.to_thread(_write)
        except Exception as exc:
            logger.warning("upstream_call_log_failed", extra={"error": type(exc).__name__})

    async def _safe_request(
        self,
        target: TargetRef,
        method: str,
        path: str,
        *,
        query: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout_s: float | None = None,
        max_bytes: int = MAX_JSON_BYTES,
    ) -> tuple[_RawResponse | None, _Failure | None]:
        try:
            return (
                await self._request(
                    target,
                    method,
                    path,
                    query=query,
                    json_body=json_body,
                    timeout_s=timeout_s,
                    max_bytes=max_bytes,
                ),
                None,
            )
        except SSRFError as exc:
            return None, _Failure(ErrorCode.TARGET_BLOCKED.value, str(exc))
        except endpoints.EndpointNotAllowedError as exc:
            return None, _Failure(ErrorCode.INTERNAL.value, str(exc))
        except httpx.TimeoutException as exc:
            return None, _Failure(
                ErrorCode.UPSTREAM_TIMEOUT.value, redact(f"upstream timeout: {exc}")
            )
        except httpx.TransportError as exc:
            return None, _Failure(
                ErrorCode.UPSTREAM_UNREACHABLE.value,
                redact(f"upstream unreachable: {type(exc).__name__}: {exc}"),
            )
        except _TooLarge as exc:
            return None, _Failure(ErrorCode.EXPORT_TOO_LARGE.value, str(exc))
        except httpx.HTTPError as exc:
            return None, _Failure(
                ErrorCode.UPSTREAM_ERROR.value,
                redact(f"upstream error: {type(exc).__name__}"),
            )
        except Exception as exc:
            logger.warning("upstream_unexpected", extra={"error": type(exc).__name__})
            return None, _Failure(
                ErrorCode.UPSTREAM_ERROR.value,
                redact(f"upstream error: {type(exc).__name__}"),
            )

    @staticmethod
    def _json_body(raw: _RawResponse) -> Any:
        try:
            return json.loads(raw.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None

    @staticmethod
    def _error_message(raw: _RawResponse) -> str:
        body = HttpServiceClient._json_body(raw)
        if isinstance(body, dict):
            detail = body.get("detail") or body.get("message")
            if detail is not None:
                return str(detail)
        return f"HTTP {raw.status}"

    # --- protocol methods -------------------------------------------------
    async def health(self, target: TargetRef) -> HealthResult:
        raw, failure = await self._safe_request(
            target,
            "GET",
            endpoints.HEALTH_PATH,
            timeout_s=HEALTH_READ_TIMEOUT_S,
            max_bytes=MAX_HEALTH_BYTES,
        )
        if failure is not None or raw is None:
            return HealthResult(
                target=target,
                error=failure.message if failure else "no response",
                error_code=failure.code if failure else ErrorCode.UPSTREAM_ERROR.value,
            )
        if raw.status not in (200, 503):
            return HealthResult(
                target=target,
                http_status=raw.status,
                response_ms=raw.duration_ms,
                error=self._error_message(raw),
                error_code=ErrorCode.UPSTREAM_ERROR.value,
            )
        body = self._json_body(raw)
        if body is None:
            return HealthResult(
                target=target,
                http_status=raw.status,
                response_ms=raw.duration_ms,
                error="invalid health payload (not JSON)",
                error_code=ErrorCode.UPSTREAM_BAD_RESPONSE.value,
            )
        parsed = parse_health_response(raw.status, body)
        return HealthResult(
            target=target,
            http_status=raw.status,
            parsed=parsed,
            response_ms=raw.duration_ms,
            error=parsed.error,
        )

    async def job_detail(self, target: TargetRef, job_id: str) -> JobDetailResult:
        try:
            valid_id = endpoints.validate_job_id(job_id)
        except ValueError as exc:
            return JobDetailResult(
                job_id=job_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        raw, failure = await self._safe_request(
            target,
            "GET",
            endpoints.JOB_DETAIL_PATH,
            query={"job_id": valid_id, "page": "1", "size": "100"},
        )
        if failure is not None or raw is None:
            return JobDetailResult(
                job_id=valid_id,
                error=failure.message if failure else "no response",
                error_code=failure.code if failure else ErrorCode.UPSTREAM_ERROR.value,
            )
        if raw.status == 404:
            return JobDetailResult(job_id=valid_id, http_status=404, not_found=True)
        body = self._json_body(raw)
        if raw.status != 200 or not isinstance(body, dict):
            return JobDetailResult(
                job_id=valid_id,
                http_status=raw.status,
                error=self._error_message(raw),
                error_code=(
                    ErrorCode.UPSTREAM_BAD_RESPONSE.value
                    if raw.status == 200
                    else ErrorCode.UPSTREAM_ERROR.value
                ),
            )
        return JobDetailResult(job_id=valid_id, http_status=200, payload=body)

    async def task_detail(self, target: TargetRef, task_id: str) -> TaskDetailResult:
        try:
            valid_id = endpoints.validate_task_id(task_id)
        except ValueError as exc:
            return TaskDetailResult(
                task_id=task_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        raw, failure = await self._safe_request(
            target,
            "GET",
            endpoints.TASK_DETAIL_PATH,
            query={"task_id": valid_id},
        )
        if failure is not None or raw is None:
            return TaskDetailResult(
                task_id=valid_id,
                error=failure.message if failure else "no response",
                error_code=failure.code if failure else ErrorCode.UPSTREAM_ERROR.value,
            )
        if raw.status == 404:
            return TaskDetailResult(task_id=valid_id, http_status=404, not_found=True)
        body = self._json_body(raw)
        if raw.status != 200 or not isinstance(body, dict):
            return TaskDetailResult(
                task_id=valid_id,
                http_status=raw.status,
                error=self._error_message(raw),
                error_code=(
                    ErrorCode.UPSTREAM_BAD_RESPONSE.value
                    if raw.status == 200
                    else ErrorCode.UPSTREAM_ERROR.value
                ),
            )
        return TaskDetailResult(task_id=valid_id, http_status=200, payload=body)

    async def task_lint(self, target: TargetRef, task_id: str) -> TaskLintResult:
        try:
            valid_id = endpoints.validate_task_id(task_id)
        except ValueError as exc:
            return TaskLintResult(
                task_id=task_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        raw, failure = await self._safe_request(
            target,
            "GET",
            endpoints.TASK_LINT_PATH,
            query={"task_id": valid_id},
        )
        if failure is not None or raw is None:
            return TaskLintResult(
                task_id=valid_id,
                error=failure.message if failure else "no response",
                error_code=failure.code if failure else ErrorCode.UPSTREAM_ERROR.value,
            )
        if raw.status == 409:
            return TaskLintResult(
                task_id=valid_id,
                http_status=409,
                error=self._error_message(raw),
                error_code=ErrorCode.CONFLICT_STATE_CHANGED.value,
            )
        if raw.status == 404:
            return TaskLintResult(
                task_id=valid_id,
                http_status=404,
                error=self._error_message(raw),
                error_code=ErrorCode.NOT_FOUND.value,
            )
        body = self._json_body(raw)
        violations = body.get("violations") if isinstance(body, dict) else None
        if raw.status != 200 or not isinstance(violations, list):
            return TaskLintResult(
                task_id=valid_id,
                http_status=raw.status,
                error=self._error_message(raw),
                error_code=(
                    ErrorCode.UPSTREAM_BAD_RESPONSE.value
                    if raw.status == 200
                    else ErrorCode.UPSTREAM_ERROR.value
                ),
            )
        return TaskLintResult(
            task_id=valid_id,
            http_status=200,
            violations=[item for item in violations if isinstance(item, dict)],
        )

    async def export_csv(self, target: TargetRef, job_id: str) -> ExportResult:
        try:
            path = endpoints.job_export_csv_path(job_id)
            valid_id = endpoints.validate_job_id(job_id)
        except ValueError as exc:
            return ExportResult(
                job_id=job_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        raw, failure = await self._safe_request(
            target,
            "GET",
            path,
            timeout_s=self._settings.upstream_export_timeout_s,
            max_bytes=MAX_CSV_BYTES,
        )
        if failure is not None or raw is None:
            return ExportResult(
                job_id=valid_id,
                error=failure.message if failure else "no response",
                error_code=failure.code if failure else ErrorCode.UPSTREAM_ERROR.value,
                too_large=bool(
                    failure and failure.code == ErrorCode.EXPORT_TOO_LARGE.value
                ),
            )
        content_type = raw.headers.get("Content-Type", "")
        if raw.status == 404:
            return ExportResult(
                job_id=valid_id,
                http_status=404,
                error_code=ErrorCode.NOT_FOUND.value,
                error="job not found",
            )
        if raw.status != 200:
            return ExportResult(
                job_id=valid_id,
                http_status=raw.status,
                error=self._error_message(raw),
                error_code=ErrorCode.UPSTREAM_ERROR.value,
            )
        if "json" in content_type.lower():
            return ExportResult(
                job_id=valid_id,
                http_status=200,
                content_type=content_type,
                error="service returned JSON instead of CSV",
                error_code=ErrorCode.UPSTREAM_BAD_RESPONSE.value,
            )
        filename = self._filename(raw.headers) or f"job_{valid_id}_report.csv"
        return ExportResult(
            job_id=valid_id,
            http_status=200,
            content=raw.body,
            content_type=content_type or "text/csv; charset=utf-8",
            filename=filename,
        )

    async def export_html(self, target: TargetRef, job_id: str) -> ExportResult:
        try:
            path = endpoints.job_export_html_path(job_id)
            valid_id = endpoints.validate_job_id(job_id)
        except ValueError as exc:
            return ExportResult(
                job_id=job_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        raw, failure = await self._safe_request(
            target,
            "GET",
            path,
            timeout_s=self._settings.upstream_export_timeout_s,
            max_bytes=MAX_HTML_BYTES,
        )
        if failure is not None or raw is None:
            return ExportResult(
                job_id=valid_id,
                error=failure.message if failure else "no response",
                error_code=failure.code if failure else ErrorCode.UPSTREAM_ERROR.value,
                too_large=bool(
                    failure and failure.code == ErrorCode.EXPORT_TOO_LARGE.value
                ),
            )
        content_type = raw.headers.get("Content-Type", "")
        if raw.status == 404:
            return ExportResult(
                job_id=valid_id,
                http_status=404,
                error_code=ErrorCode.NOT_FOUND.value,
                error="job not found",
            )
        if raw.status != 200:
            return ExportResult(
                job_id=valid_id,
                http_status=raw.status,
                error=self._error_message(raw),
                error_code=ErrorCode.UPSTREAM_ERROR.value,
            )
        if "json" in content_type.lower():
            # Documented 200-error case: generation failed, body is JSON.
            return ExportResult(
                job_id=valid_id,
                http_status=200,
                content=raw.body,
                content_type=content_type,
                error=self._error_message(raw),
                error_code=ErrorCode.EXPORT_GENERATION_FAILED.value,
                error_detail=self._json_body(raw),
            )
        filename = self._filename(raw.headers) or f"job_{valid_id}_report.html"
        return ExportResult(
            job_id=valid_id,
            http_status=200,
            content=raw.body,
            content_type=content_type or "text/html; charset=utf-8",
            filename=filename,
        )

    async def retry(self, target: TargetRef, task_ids: Sequence[str]) -> RetryResult:
        if not task_ids:
            return RetryResult(error="task_ids must not be empty")
        if len(task_ids) > 100:
            return RetryResult(error="at most 100 task ids per retry batch")
        raw, failure = await self._safe_request(
            target,
            "POST",
            endpoints.TASK_RETRY_PATH,
            json_body={"task_ids": list(task_ids)},
        )
        if failure is not None or raw is None:
            return RetryResult(
                error=failure.message if failure else "no response",
                error_code=failure.code if failure else ErrorCode.UPSTREAM_ERROR.value,
            )
        body = self._json_body(raw)
        if raw.status != 200 or not isinstance(body, dict):
            return RetryResult(
                http_status=raw.status,
                error=self._error_message(raw),
                error_code=ErrorCode.UPSTREAM_ERROR.value,
            )
        submitted = body.get("submitted_tasks")
        failed = body.get("failed_submissions")
        return RetryResult(
            submitted_tasks=[str(item) for item in submitted]
            if isinstance(submitted, list)
            else [],
            failed_submissions=[
                {str(key): str(value) for key, value in item.items()}
                for item in failed
                if isinstance(item, dict)
            ]
            if isinstance(failed, list)
            else [],
            http_status=200,
        )

    async def cancel(self, target: TargetRef, job_id: str) -> CancelResult:
        try:
            path = endpoints.job_cancel_path(job_id)
            valid_id = endpoints.validate_job_id(job_id)
        except ValueError as exc:
            return CancelResult(
                job_id=job_id, error=str(exc), error_code=ErrorCode.VALIDATION_ERROR.value
            )
        raw, failure = await self._safe_request(target, "POST", path)
        if failure is not None or raw is None:
            return CancelResult(
                job_id=valid_id,
                error=failure.message if failure else "no response",
                error_code=failure.code if failure else ErrorCode.UPSTREAM_ERROR.value,
            )
        if raw.status == 404:
            return CancelResult(
                job_id=valid_id,
                http_status=404,
                not_found=True,
                error_code=ErrorCode.NOT_FOUND.value,
            )
        if raw.status == 409:
            return CancelResult(
                job_id=valid_id,
                http_status=409,
                conflict=True,
                error=self._error_message(raw),
                error_code=ErrorCode.CONFLICT_STATE_CHANGED.value,
            )
        body = self._json_body(raw)
        if raw.status != 200 or not isinstance(body, dict):
            return CancelResult(
                job_id=valid_id,
                http_status=raw.status,
                error=self._error_message(raw),
                error_code=ErrorCode.UPSTREAM_ERROR.value,
            )
        return CancelResult(
            job_id=str(body.get("job_id") or valid_id),
            status=str(body.get("status")) if body.get("status") is not None else None,
            cancelled_tasks=int(body.get("cancelled_tasks") or 0),
            running_tasks=int(body.get("running_tasks") or 0),
            http_status=200,
        )

    async def sql_check(
        self, target: TargetRef, sql_content: str, dialect: str
    ) -> SqlCheckResult:
        raw, failure = await self._safe_request(
            target,
            "POST",
            endpoints.SQL_CHECK_PATH,
            json_body={"sql_content": sql_content, "dialect": dialect},
            timeout_s=self._settings.upstream_read_timeout_s,
        )
        if failure is not None or raw is None:
            return SqlCheckResult(
                error=failure.message if failure else "no response",
                error_code=failure.code if failure else ErrorCode.UPSTREAM_ERROR.value,
            )
        if raw.status == 503:
            return SqlCheckResult(
                http_status=503,
                error=self._error_message(raw),
                error_code=ErrorCode.PLAYGROUND_BUSY.value,
            )
        if raw.status == 504:
            return SqlCheckResult(
                http_status=504,
                error=self._error_message(raw),
                error_code=ErrorCode.UPSTREAM_TIMEOUT.value,
            )
        body = self._json_body(raw)
        violations = body.get("violations") if isinstance(body, dict) else None
        if raw.status != 200 or not isinstance(violations, list):
            return SqlCheckResult(
                http_status=raw.status,
                error=self._error_message(raw),
                error_code=(
                    ErrorCode.UPSTREAM_BAD_RESPONSE.value
                    if raw.status == 200
                    else ErrorCode.UPSTREAM_ERROR.value
                ),
            )
        return SqlCheckResult(
            violations=[item for item in violations if isinstance(item, dict)],
            http_status=200,
            elapsed_ms=raw.duration_ms,
        )

    @staticmethod
    def _filename(headers: httpx.Headers) -> str | None:
        disposition = headers.get("Content-Disposition", "")
        for part in disposition.split(";"):
            part = part.strip()
            if part.lower().startswith("filename="):
                value = part.split("=", 1)[1].strip().strip('"')
                return value or None
        return None


__all__ = [
    "HEALTH_READ_TIMEOUT_S",
    "MAX_CSV_BYTES",
    "MAX_HEALTH_BYTES",
    "MAX_HTML_BYTES",
    "MAX_JSON_BYTES",
    "HttpServiceClient",
]
