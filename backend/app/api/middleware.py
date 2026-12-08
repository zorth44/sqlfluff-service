"""ASGI middleware: request id, response time, security headers, degraded flag.

Pure ASGI middleware (not ``BaseHTTPMiddleware``) so request-id contextvars
propagate into endpoints and logs.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..errors import ErrorCode, error_payload
from ..logging import (
    format_current_exception_redacted,
    reset_request_id,
    set_request_id,
)

logger = logging.getLogger(__name__)

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"


class DegradedState:
    """Thread-safe degraded flag owned by the circuit breaker / pollers."""

    __slots__ = ("_lock", "_value")

    def __init__(self, initial: bool = False) -> None:
        self._value = bool(initial)
        self._lock = threading.Lock()

    def get(self) -> bool:
        with self._lock:
            return self._value

    def set(self, value: bool) -> None:
        with self._lock:
            self._value = bool(value)

    def reset(self) -> None:
        self.set(False)


def _request_id_from_scope(scope: Scope) -> str:
    state = scope.get("state")
    if isinstance(state, dict):
        existing = state.get("request_id")
        if existing and _REQUEST_ID_RE.match(str(existing)):
            return str(existing)
    try:
        incoming = Headers(scope=scope).get("X-Request-ID")
    except (KeyError, TypeError):
        incoming = None
    if incoming and _REQUEST_ID_RE.match(incoming):
        return incoming
    return uuid.uuid4().hex


def _add_headers(message: Message, headers: dict[str, str]) -> None:
    mutable = MutableHeaders(scope=message)
    for key, value in headers.items():
        mutable[key] = value


def _is_api_path(scope: Scope, api_prefix: str = "/ops-api") -> bool:
    path = str(scope.get("path", ""))
    return path == api_prefix or path.startswith(f"{api_prefix}/")


def _degraded(provider: Callable[[], bool] | DegradedState) -> bool:
    if isinstance(provider, DegradedState):
        return provider.get()
    try:
        return bool(provider())
    except Exception:  # pragma: no cover - never break responses
        return True


def _contract_headers(
    scope: Scope,
    *,
    request_id: str,
    elapsed_ms: float | None = None,
    degraded: bool = False,
) -> dict[str, str]:
    headers = dict(_SECURITY_HEADERS)
    if _is_api_path(scope):
        headers["Cache-Control"] = "no-store"
        headers["Content-Security-Policy"] = _API_CSP
    if scope.get("scheme") == "https":
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    headers["X-Request-ID"] = request_id
    headers["X-Ops-Degraded"] = "1" if degraded else "0"
    if elapsed_ms is not None:
        headers["X-Response-Time"] = f"{elapsed_ms:.1f}ms"
    return headers


class ErrorBoundaryMiddleware:
    """Last-resort handler so even unhandled 500s carry the response contract.

    Starlette's ``ServerErrorMiddleware`` sits outside user middleware; without
    this boundary its 500 response would miss ``X-Request-ID``, security
    headers and ``no-store`` (§4.1).
    """

    def __init__(
        self,
        app: ASGIApp,
        provider: Callable[[], bool] | DegradedState | None = None,
    ) -> None:
        self.app = app
        self._provider = provider or (lambda: False)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        request_id = _request_id_from_scope(scope)
        state = scope.get("state")
        if not isinstance(state, dict):
            state = {}
            scope["state"] = state
        state["request_id"] = request_id
        token = set_request_id(request_id)
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            logger.error(
                "unhandled_exception: %s",
                format_current_exception_redacted(),
                extra={"path": scope.get("path"), "method": scope.get("method")},
            )
            if response_started:  # cannot rewrite a partially sent response
                raise
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            headers = _contract_headers(
                scope,
                request_id=request_id,
                elapsed_ms=elapsed_ms,
                degraded=_degraded(self._provider),
            )
            response = JSONResponse(
                status_code=500,
                content=error_payload(ErrorCode.INTERNAL, request_id=request_id),
            )

            async def send_error(message: Message) -> None:
                if message["type"] == "http.response.start":
                    _add_headers(message, headers)
                await send(message)

            await response(scope, receive, send_error)
        finally:
            reset_request_id(token)


class RequestIDMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = _request_id_from_scope(scope)
        state = scope.get("state")
        if not isinstance(state, dict):
            state = {}
            scope["state"] = state
        state["request_id"] = request_id
        token = set_request_id(request_id)

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                _add_headers(message, {"X-Request-ID": request_id})
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            reset_request_id(token)


class ResponseTimeMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        sent = False

        async def send_wrapper(message: Message) -> None:
            nonlocal sent
            if message["type"] == "http.response.start" and not sent:
                sent = True
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                _add_headers(message, {"X-Response-Time": f"{elapsed_ms:.1f}ms"})
            await send(message)

        await self.app(scope, receive, send_wrapper)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, api_prefix: str = "/ops-api") -> None:
        self.app = app
        self.api_prefix = api_prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        is_api = path == self.api_prefix or path.startswith(f"{self.api_prefix}/")
        scheme = scope.get("scheme", "http")

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = dict(_SECURITY_HEADERS)
                if is_api:
                    headers["Cache-Control"] = "no-store"
                    headers["Content-Security-Policy"] = _API_CSP
                if scheme == "https":
                    headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
                # Endpoint-provided headers win: the HTML export sets a
                # `sandbox` CSP and exports set their own Cache-Control.
                mutable = MutableHeaders(scope=message)
                for key, value in headers.items():
                    if key not in mutable:
                        mutable[key] = value
            await send(message)

        await self.app(scope, receive, send_wrapper)


class DegradedHeaderMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        provider: Callable[[], bool] | DegradedState | None = None,
    ) -> None:
        self.app = app
        self._provider = provider or (lambda: False)

    def _is_degraded(self) -> bool:
        return _degraded(self._provider)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        value = "1" if self._is_degraded() else "0"

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                _add_headers(message, {"X-Ops-Degraded": value})
            await send(message)

        await self.app(scope, receive, send_wrapper)


def install_middlewares(
    app: Any,
    *,
    degraded_state: DegradedState | None = None,
) -> None:
    """Add middleware in the right order (last added is outermost).

    ``app`` is a FastAPI/Starlette instance; typed loosely to avoid an import
    cycle with ``main.py``.
    """
    state = degraded_state or DegradedState()
    app.add_middleware(DegradedHeaderMiddleware, provider=state)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(ResponseTimeMiddleware)
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(ErrorBoundaryMiddleware, provider=state)


__all__ = [
    "DegradedHeaderMiddleware",
    "DegradedState",
    "ErrorBoundaryMiddleware",
    "RequestIDMiddleware",
    "ResponseTimeMiddleware",
    "SecurityHeadersMiddleware",
    "install_middlewares",
]
