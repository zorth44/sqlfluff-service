"""Response envelope, freshness metadata, pagination and viewer masking (§4.1, I5/I9)."""

from __future__ import annotations

import base64
import binascii
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from ..clock import console_iso, utc_now_iso
from ..constants import PAGE_SIZE_MAX
from ..errors import ErrorCode, OpsError

_VALID_TIERS = frozenset({"T0", "T1", "T2", "T3"})


def validate_pagination(
    page: int, page_size: int, *, max_page_size: int = PAGE_SIZE_MAX
) -> tuple[int, int]:
    if page < 1:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "page 必须大于等于 1",
            details={"field": "page"},
        )
    if page_size < 1 or page_size > max_page_size:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            f"page_size 必须在 1..{max_page_size} 之间",
            details={"field": "page_size", "max": max_page_size},
        )
    return page, page_size


def freshness_payload(
    tier: str,
    lag_seconds: int,
    as_of: datetime | str | None = None,
) -> dict[str, Any]:
    """``{"tier","lag_seconds","as_of"}`` — always present on T1/T2 (I9)."""
    if tier not in _VALID_TIERS:
        raise ValueError(f"unknown freshness tier: {tier}")
    if isinstance(as_of, datetime):
        rendered = console_iso(as_of)
    elif isinstance(as_of, str) and as_of:
        rendered = as_of
    else:
        rendered = utc_now_iso()
    return {
        "tier": tier,
        "lag_seconds": max(0, int(lag_seconds)),
        "as_of": rendered,
    }


def list_envelope(
    items: Sequence[Any],
    *,
    page: int,
    page_size: int,
    total: int,
    tier: str,
    lag_seconds: int = 0,
    as_of: datetime | str | None = None,
    degraded: bool = False,
    max_page_size: int = PAGE_SIZE_MAX,
    **extra: Any,
) -> dict[str, Any]:
    page, page_size = validate_pagination(page, page_size, max_page_size=max_page_size)
    total = max(0, int(total))
    as_of_value = as_of if isinstance(as_of, str) else console_iso(as_of or _now())
    envelope: dict[str, Any] = {
        "items": list(items),
        "page": page,
        "page_size": page_size,
        "total": total,
        "has_next": page * page_size < total,
        "as_of": as_of_value,
        "freshness": freshness_payload(tier, lag_seconds, as_of_value),
        "degraded": bool(degraded),
    }
    envelope.update(extra)
    return envelope


def _now() -> datetime:
    from ..clock import utc_now

    return utc_now()


def masked_violation(item: Mapping[str, Any]) -> dict[str, Any]:
    """Viewer projection: hide SQL text/support and flag the payload (I5)."""
    masked = dict(item)
    masked["sql_line"] = None
    masked["support"] = None
    masked["masked"] = True
    return masked


def mask_violations(
    items: Sequence[Mapping[str, Any]], *, can_read_sql_text: bool
) -> list[dict[str, Any]]:
    if can_read_sql_text:
        return [dict(item) for item in items]
    return [masked_violation(item) for item in items]


def mask_payload(value: Any, *, can_read_sql_text: bool) -> Any:
    """Recursively null ``sql_line``/``support`` for viewers.

    Only dicts that actually carry one of those keys get ``masked: true`` so
    the flag does not leak onto unrelated metadata objects.
    """
    if can_read_sql_text:
        return value
    if isinstance(value, Mapping):
        masked: dict[Any, Any] = {}
        touched = False
        for key, item in value.items():
            if key in {"sql_line", "support"}:
                masked[key] = None
                touched = True
            else:
                masked[key] = mask_payload(item, can_read_sql_text=False)
        if touched:
            masked["masked"] = True
        return masked
    if isinstance(value, list):
        return [mask_payload(item, can_read_sql_text=False) for item in value]
    if isinstance(value, tuple):
        return tuple(mask_payload(item, can_read_sql_text=False) for item in value)
    return value


def export_headers(*, masked: bool) -> dict[str, str]:
    headers = {
        "Cache-Control": "no-store",
        "Content-Type": "text/csv; charset=utf-8",
    }
    if masked:
        headers["X-Ops-Masked"] = "true"
    return headers


def encode_cursor(created_at: str, identifier: str) -> str:
    raw = f"{created_at}|{identifier}".encode()
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[str, str]:
    padded = cursor + "=" * (-len(cursor) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR, "cursor 无效", details={"field": "cursor"}
        ) from exc
    if "|" not in raw:
        raise OpsError(ErrorCode.VALIDATION_ERROR, "cursor 无效", details={"field": "cursor"})
    created_at, identifier = raw.split("|", 1)
    return created_at, identifier


__all__ = [
    "decode_cursor",
    "encode_cursor",
    "export_headers",
    "freshness_payload",
    "list_envelope",
    "mask_payload",
    "mask_violations",
    "masked_violation",
    "validate_pagination",
]
