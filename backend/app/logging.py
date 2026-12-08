"""Structured JSON logging with request correlation and secret redaction (I10)."""

from __future__ import annotations

import json
import logging
import re
import sys
import traceback
from collections.abc import Mapping
from contextvars import ContextVar, Token
from typing import Any

from .clock import utc_now_iso

request_id_var: ContextVar[str | None] = ContextVar("ops_request_id", default=None)
auth_mode_var: ContextVar[str | None] = ContextVar("ops_auth_mode", default=None)

_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    # user:password@ inside any URL
    (re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://[^:/\s]+:)([^@\s]+)(@)"), r"\1[REDACTED]\3"),
    # password=..., "token": "...", authorization: ...
    (
        re.compile(
            r"(?i)((?:password|passwd|pwd|token|secret|api[_-]?key|authorization|"
            r"csrf[_-]?token|session[_-]?token)[\"']?\s*[:=]\s*[\"']?)([^\"',\s}&]+)"
        ),
        r"\1[REDACTED]",
    ),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1[REDACTED]"),
    (re.compile(r"scrypt\$[0-9]+\$[0-9]+\$[0-9]+\$[0-9a-f]+\$[0-9a-f]+"), "scrypt$[REDACTED]"),
)

_STANDARD_LOG_ATTRS = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "taskName",
        "message",
        "asctime",
        "request_id",
        "auth_mode",
    }
)


def redact(text: str) -> str:
    """Redact DSN credentials, passwords, bearer tokens and scrypt hashes."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def format_current_exception_redacted() -> str:
    """Redacted traceback for the active exception (safe with any handler)."""
    return redact(traceback.format_exc())


def set_request_id(value: str | None) -> Token[str | None]:
    return request_id_var.set(value)


def reset_request_id(token: Token[str | None]) -> None:
    request_id_var.reset(token)


def get_request_id() -> str | None:
    return request_id_var.get()


def set_auth_mode(value: str | None) -> Token[str | None]:
    return auth_mode_var.set(value)


class JsonFormatter(logging.Formatter):
    """One JSON object per line; unknowns are stringified, secrets are removed."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": utc_now_iso(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = getattr(record, "request_id", None) or request_id_var.get()
        if request_id:
            payload["request_id"] = request_id
        auth_mode = getattr(record, "auth_mode", None) or auth_mode_var.get()
        if auth_mode:
            payload["auth_mode"] = auth_mode

        for key, value in record.__dict__.items():
            if key in _STANDARD_LOG_ATTRS or key.startswith("_"):
                continue
            payload[key] = value

        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        elif record.exc_text:
            payload["exc_info"] = record.exc_text

        try:
            line = json.dumps(payload, ensure_ascii=False, default=str)
        except (TypeError, ValueError):  # pragma: no cover - defensive
            line = json.dumps(
                {"ts": payload["ts"], "level": payload["level"], "message": payload["message"]},
                ensure_ascii=False,
            )
        return redact(line)


def configure_logging(level: str = "INFO") -> None:
    """Install the JSON formatter on the root logger (idempotent)."""
    root = logging.getLogger()
    root.setLevel(level.upper())
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    # Access logs would duplicate the structured request log; keep errors only.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.error").setLevel(level.upper())


def log_extra(**fields: Any) -> Mapping[str, Any]:
    """Convenience wrapper for ``logger.info(..., extra=log_extra(...))``."""
    return fields


__all__ = [
    "JsonFormatter",
    "auth_mode_var",
    "configure_logging",
    "format_current_exception_redacted",
    "get_request_id",
    "log_extra",
    "redact",
    "request_id_var",
    "reset_request_id",
    "set_auth_mode",
    "set_request_id",
]
