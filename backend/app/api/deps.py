"""Application container and FastAPI dependencies (§4.2, §4.6).

The container is created once per process by :mod:`app.main` during lifespan and
attached to ``app.state.container``.  Routes depend on :func:`get_container` and
:func:`require_perm`, never on module-level globals.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa
from fastapi import Depends, Request
from sqlalchemy.engine import Engine

from ..api.middleware import DegradedState
from ..api.rate_limit import SlidingWindowRateLimiter
from ..api.responses import freshness_payload, list_envelope
from ..api.security import client_ip, csrf_required, resolve_proxy_username
from ..api.singleflight import SingleFlightTTLCache
from ..clock import SourceClock, console_iso, parse_ts, source_iso, utc_now, utc_now_iso
from ..config import Settings
from ..constants import PAGE_SIZE_MAX, has_permission
from ..domain.enums import AuthMode, Permission
from ..errors import ErrorCode, OpsError
from ..services.audit_service import AuditActor, AuditService
from ..services.auth_service import AuthIdentity, AuthService
from ..services.datasource_service import DatasourceService
from ..services.demo_service import DemoService
from ..services.explorer_service import ExplorerService
from ..services.health_poller import HealthPoller
from ..services.integrity_service import IntegrityService
from ..services.poller import STATE_LAST_POLL_AT, Poller
from ..services.retention_service import RetentionService
from ..services.rollup_service import RollupService
from ..services.service_hub_service import ServiceHubService
from ..source.budget import (
    CircuitOpenError,
    SourceBudgetExceededError,
    SourceError,
    SourceQueryError,
    SourceTimeoutError,
    SourceUnavailableError,
)
from ..source.repo import SourceRepo
from ..store import Repos
from ..store.models import agg_daily_totals
from ..upstream.base import ServiceClient, TargetRef

logger = logging.getLogger(__name__)

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_ANALYTICS_WINDOWS: dict[str, int] = {"7d": 7, "14d": 14, "30d": 30, "90d": 90}
_MAX_WINDOW_DAYS = 31


@dataclass(slots=True)
class AppContainer:
    """Everything a request handler may need, built once per process."""

    settings: Settings
    console_engine: Engine
    repos: Repos
    source_engine: Engine | None
    source_repo: SourceRepo | None
    source_available: bool
    source_error: str | None
    upstream_client: ServiceClient | None
    cache: SingleFlightTTLCache[Any]
    rate_limiter: SlidingWindowRateLimiter
    auth_service: AuthService
    audit_service: AuditService
    poller: Poller | None
    health_poller: HealthPoller | None
    rollup_service: RollupService
    integrity_service: IntegrityService
    retention_service: RetentionService
    demo_service: DemoService
    datasource_service: DatasourceService
    explorer_service: ExplorerService
    service_hub_service: ServiceHubService
    source_datasource_id: int | None = None
    source_fingerprint: str | None = None
    degraded_state: DegradedState = field(default_factory=DegradedState)
    playground_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    startup: dict[str, Any] = field(default_factory=dict)

    # --- state helpers ----------------------------------------------------
    def source_configured(self) -> bool:
        return self.source_repo is not None

    def is_degraded(self) -> bool:
        """True when the console is serving read-model data only."""
        if self.source_repo is None:
            return True
        if self.degraded_state.get():
            return True
        try:
            raw = self.repos.operations.get_state("last_poll_error")
        except Exception:  # pragma: no cover - defensive
            return True
        if raw is None:
            return not self.source_available
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            value = raw
        return value not in (None, "", "null")


# ---------------------------------------------------------------------------
# Container / identity dependencies
# ---------------------------------------------------------------------------
def get_container(request: Request) -> AppContainer:
    container = getattr(request.app.state, "container", None)
    if container is None:
        raise OpsError(ErrorCode.INTERNAL, "应用尚未完成初始化")
    return container  # type: ignore[no-any-return]


def get_current_user(
    request: Request,
    container: AppContainer = Depends(get_container),
) -> AuthIdentity:
    settings = container.settings
    session_token = request.cookies.get(settings.session_cookie_name)
    proxy_username: str | None = None
    if settings.auth_mode is AuthMode.PROXY:
        proxy_username = resolve_proxy_username(
            request.headers, client_ip(request), settings
        )
    identity = container.auth_service.resolve_identity(
        session_token=session_token, proxy_username=proxy_username
    )
    request.state.identity = identity
    return identity


def verify_csrf(
    request: Request,
    identity: AuthIdentity = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> AuthIdentity:
    """Double-submit CSRF check for unsafe methods (local mode checks the session)."""
    if csrf_required(request.method):
        container.auth_service.validate_request_csrf(
            identity,
            header_value=request.headers.get(container.settings.csrf_header_name),
            cookie_value=request.cookies.get(container.settings.csrf_cookie_name),
        )
    return identity


def require_perm(
    permission: Permission | str,
    *,
    mutation: bool | None = None,
) -> Callable[..., AuthIdentity]:
    """Build a dependency enforcing RBAC, CSRF and (for mutations) the kill switch.

    ``mutation=None`` treats ``mutate.job``/``mutate.task`` as mutations.  Admin
    and tool operations pass ``mutation=True`` explicitly.  Read-only POSTs
    (``/failures/retry/preflight``) pass ``mutation=False``.
    """
    try:
        required = Permission(permission)
    except ValueError as exc:  # pragma: no cover - programming error
        raise ValueError(f"unknown permission: {permission!r}") from exc

    def dependency(
        request: Request,
        identity: AuthIdentity = Depends(get_current_user),
        container: AppContainer = Depends(get_container),
    ) -> AuthIdentity:
        if not has_permission(identity.role, required):
            raise OpsError(ErrorCode.FORBIDDEN, details={"permission": required.value})
        unsafe = request.method.upper() not in _SAFE_METHODS
        if unsafe:
            container.auth_service.validate_request_csrf(
                identity,
                header_value=request.headers.get(container.settings.csrf_header_name),
                cookie_value=request.cookies.get(container.settings.csrf_cookie_name),
            )
            is_mutation = (
                mutation
                if mutation is not None
                else required in {Permission.MUTATE_JOB, Permission.MUTATE_TASK}
            )
            if is_mutation:
                container.auth_service.require_mutations_enabled()
        return identity

    return dependency


def audit_actor(identity: AuthIdentity, request: Request) -> AuditActor:
    return AuditActor(
        actor_id=identity.user_id,
        actor_name=identity.username,
        actor_role=identity.role.value,
        auth_mode=identity.auth_mode.value,
        ip=client_ip(request),
    )


def request_id_of(request: Request) -> str:
    value = getattr(request.state, "request_id", None)
    return str(value) if value else (utc_now_iso())


def permissions_for(identity: AuthIdentity) -> list[str]:
    return sorted(
        permission.value
        for permission in Permission
        if has_permission(identity.role, permission)
    )


# ---------------------------------------------------------------------------
# Clock / freshness helpers
# ---------------------------------------------------------------------------
def source_clock(container: AppContainer) -> SourceClock | None:
    repo = container.source_repo
    if repo is None:
        return None
    try:
        return repo.clock()
    except SourceError:
        return None


def db_now(container: AppContainer) -> datetime:
    """Source ``db_now`` when reachable, else the console clock (degraded)."""
    clock = source_clock(container)
    return clock.db_now if clock is not None else utc_now()


def freshness_for(container: AppContainer, tier: str) -> dict[str, Any]:
    """Freshness metadata for a tier (§1.2, I9)."""
    now = utc_now()
    if tier == "T0":
        return freshness_payload("T0", 0, console_iso(now))
    if tier == "T1":
        last = _last_poll_at(container)
        if last is None:
            return freshness_payload("T1", 0, console_iso(now))
        lag = max(0, int((now - last).total_seconds()))
        return freshness_payload("T1", lag, console_iso(last))
    if tier == "T2":
        last_rollup = _last_rollup_at(container)
        if last_rollup is None:
            return freshness_payload("T2", 0, console_iso(now))
        lag = max(0, int((now - last_rollup).total_seconds()))
        return freshness_payload("T2", lag, console_iso(last_rollup))
    return freshness_payload("T3", 0, console_iso(now))


def _last_poll_at(container: AppContainer) -> datetime | None:
    try:
        raw = container.repos.operations.get_state_json(STATE_LAST_POLL_AT)
    except Exception:  # pragma: no cover - defensive
        return None
    if not isinstance(raw, str):
        return None
    return parse_ts(raw)


def _last_rollup_at(container: AppContainer) -> datetime | None:
    try:
        with container.console_engine.connect() as conn:
            row = conn.execute(
                sa.select(sa.func.max(agg_daily_totals.c.computed_at))
            ).first()
    except sa.exc.SQLAlchemyError:  # pragma: no cover - defensive
        return None
    if row is None or row[0] is None:
        return None
    return parse_ts(str(row[0]))


def cursor_envelope(
    items: Sequence[Any],
    *,
    next_cursor: str | None,
    tier: str,
    lag_seconds: int = 0,
    as_of: datetime | str | None = None,
    degraded: bool = False,
    masked: bool | None = None,
) -> dict[str, Any]:
    as_of_value = as_of if isinstance(as_of, str) else console_iso(as_of or utc_now())
    envelope: dict[str, Any] = {
        "items": list(items),
        "next_cursor": next_cursor,
        "has_next": next_cursor is not None,
        "as_of": as_of_value,
        "freshness": freshness_payload(tier, lag_seconds, as_of_value),
        "degraded": bool(degraded),
    }
    if masked is not None:
        envelope["masked"] = bool(masked)
    return envelope


def list_response(
    items: Sequence[Any],
    *,
    page: int,
    page_size: int,
    total: int,
    container: AppContainer,
    tier: str = "T1",
    **extra: Any,
) -> dict[str, Any]:
    freshness = freshness_for(container, tier)
    return list_envelope(
        items,
        page=page,
        page_size=page_size,
        total=total,
        tier=tier,
        lag_seconds=int(freshness["lag_seconds"]),
        as_of=str(freshness["as_of"]),
        degraded=container.is_degraded(),
        **extra,
    )


# ---------------------------------------------------------------------------
# Time-window / source-bound helpers
# ---------------------------------------------------------------------------
def parse_analytics_window(window: str | None, *, default: str = "7d") -> tuple[str, int]:
    value = (window or default).strip().lower()
    days = _ANALYTICS_WINDOWS.get(value)
    if days is None:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            f"window 必须是 {', '.join(_ANALYTICS_WINDOWS)} 之一",
            details={"field": "window", "allowed": list(_ANALYTICS_WINDOWS)},
        )
    return value, days


def parse_window_days(
    window: str | None, *, default: str = "7d", max_days: int = _MAX_WINDOW_DAYS
) -> tuple[str, int]:
    value, days = parse_analytics_window(window, default=default)
    if days > max_days:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            f"window 不能超过 {max_days} 天",
            details={"field": "window", "max_days": max_days},
        )
    return value, days


def window_since_day(
    days: int,
    *,
    clock: SourceClock | None = None,
    reference_now: datetime | None = None,
) -> str:
    """First ``YYYY-MM-DD`` day of an N-day window in the source DB calendar.

    Rollup buckets are keyed by the source wall-clock date, so the window must
    follow ``db_now``; using console UTC during 00:00-08:00 CST skips today's
    bucket.
    """
    reference = reference_now or (clock.db_now if clock is not None else None) or utc_now()
    return (reference.date() - timedelta(days=max(0, days - 1))).isoformat()


def parse_duration_seconds(value: str | None, *, default_seconds: int = 3600) -> int:
    """Parse ``60m`` / ``6h`` / ``7d`` / bare seconds into a duration."""
    if value is None or not str(value).strip():
        return default_seconds
    text = str(value).strip().lower()
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    suffix = text[-1]
    try:
        seconds = (
            int(float(text[:-1]) * units[suffix])
            if suffix in units
            else int(float(text))
        )
    except (TypeError, ValueError) as exc:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "时间窗口格式无效",
            details={"field": "window", "value": value},
        ) from exc
    if seconds <= 0:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "时间窗口必须为正数",
            details={"field": "window"},
        )
    return seconds


def _is_aware_timestamp(text: str) -> bool:
    """True when the user supplied a ``Z``/offset timestamp (UTC family)."""
    if text.endswith(("Z", "z")):
        return True
    # Only the time part can carry an offset; a bare date has no time part.
    tail = text[10:] if len(text) > 10 else ""
    return "+" in tail or "-" in tail


def _parse_bound(
    value: str | None, *, end: bool = False
) -> tuple[datetime | None, bool]:
    if value is None or not str(value).strip():
        return None, False
    text = str(value).strip()
    parsed = parse_ts(text)
    if parsed is None:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            "时间格式无效",
            details={"field": "created_to" if end else "created_from"},
        )
    if end and len(text) == 10 and text[4] == "-" and text[7] == "-":
        # A date-only upper bound covers the whole day.
        parsed = parsed.replace(hour=23, minute=59, second=59, microsecond=999999)
    return parsed, _is_aware_timestamp(text)


def _source_clock_offset(clock: SourceClock | None) -> timedelta:
    """DB wall-clock minus UTC, rounded to the nearest 15 minutes."""
    if clock is None or clock.db_utc_now is None:
        return timedelta(0)
    seconds = (clock.db_now - clock.db_utc_now).total_seconds()
    quarters = round(seconds / 900.0)
    return timedelta(minutes=15 * quarters)


def source_bounds(
    created_from: str | None,
    created_to: str | None,
    *,
    default_days: int = 7,
    max_days: int = _MAX_WINDOW_DAYS,
    clock: SourceClock | None = None,
    reference_now: datetime | None = None,
) -> tuple[str | None, str | None]:
    """Normalize API bounds to source wall-time strings (no ``Z``).

    The read model stores source-copied wall times, so bounds must be rendered
    in the source DB's clock family:

    * default/anchor arithmetic uses ``reference_now`` (source ``db_now``);
    * an explicit ``Z``/offset bound is converted with the source offset
      ``db_now - db_utc_now`` before comparison;
    * when the caller did not supply ``created_to`` the upper bound is left
      open (``None``) — clamping it to console ``utc_now()`` used to hide the
      newest 8 hours of CST-stamped rows.
    """
    reference = (
        reference_now or (clock.db_now if clock is not None else None) or utc_now()
    )
    offset = _source_clock_offset(clock)
    start, start_aware = _parse_bound(created_from)
    end, end_aware = _parse_bound(created_to)
    if start is not None and start_aware:
        start = start + offset
    if end is not None and end_aware:
        end = end + offset

    from_supplied = start is not None
    if not from_supplied:
        start = (end or reference) - timedelta(days=default_days)
    # ``end`` deliberately stays None when the caller omitted ``created_to``.

    if start is not None and end is not None:
        if start > end:
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                "created_from 不能晚于 created_to",
                details={"field": "created_from"},
            )
        if (end - start) > timedelta(days=max_days):
            raise OpsError(
                ErrorCode.VALIDATION_ERROR,
                f"时间范围不能超过 {max_days} 天",
                details={"field": "created_from", "max_days": max_days},
            )
    elif (
        from_supplied
        and start is not None
        and (reference - start) > timedelta(days=max_days)
    ):
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            f"时间范围不能超过 {max_days} 天",
            details={"field": "created_from", "max_days": max_days},
        )
    return (
        source_iso(start) if start is not None else None,
        source_iso(end) if end is not None else None,
    )


def validate_page_size(page_size: int, *, maximum: int = PAGE_SIZE_MAX) -> int:
    if page_size < 1 or page_size > maximum:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR,
            f"page_size 必须在 1..{maximum} 之间",
            details={"field": "page_size", "max": maximum},
        )
    return page_size


def validate_page(page: int) -> int:
    if page < 1:
        raise OpsError(
            ErrorCode.VALIDATION_ERROR, "page 必须大于等于 1", details={"field": "page"}
        )
    return page


# ---------------------------------------------------------------------------
# Source error mapping
# ---------------------------------------------------------------------------
def source_ops_error(exc: SourceError) -> OpsError:
    if isinstance(exc, SourceTimeoutError):
        return OpsError(ErrorCode.SOURCE_TIMEOUT, details={"reason": str(exc)[:500]})
    if isinstance(exc, SourceBudgetExceededError):
        return OpsError(
            ErrorCode.SOURCE_BUDGET_EXCEEDED, details={"reason": str(exc)[:500]}
        )
    if isinstance(exc, (SourceUnavailableError, CircuitOpenError)):
        return OpsError(ErrorCode.DEGRADED_READ_MODEL_ONLY, details={"reason": str(exc)[:500]})
    if isinstance(exc, SourceQueryError):
        return OpsError(ErrorCode.SOURCE_UNAVAILABLE, details={"reason": str(exc)[:500]})
    return OpsError(ErrorCode.SOURCE_UNAVAILABLE, details={"reason": str(exc)[:500]})


def run_source(operation: Callable[[], Any]) -> Any:
    try:
        return operation()
    except SourceError as exc:
        raise source_ops_error(exc) from exc


# ---------------------------------------------------------------------------
# Upstream target helpers
# ---------------------------------------------------------------------------
def upstream_target(container: AppContainer) -> TargetRef:
    rows = container.repos.targets.list_targets(enabled_only=True)
    if not rows:
        raise OpsError(ErrorCode.UPSTREAM_UNREACHABLE, "尚未配置可用的实例")
    return TargetRef.from_row(rows[0])


def upstream_target_rows(container: AppContainer) -> list[dict[str, Any]]:
    return container.repos.targets.list_targets(enabled_only=True)


def parse_json(raw: Any, default: Any = None) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return default


def iso_or_none(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return source_iso(value)
    return str(value)


__all__ = [
    "AppContainer",
    "audit_actor",
    "cursor_envelope",
    "db_now",
    "freshness_for",
    "get_container",
    "get_current_user",
    "iso_or_none",
    "list_response",
    "parse_analytics_window",
    "parse_duration_seconds",
    "parse_json",
    "parse_window_days",
    "permissions_for",
    "request_id_of",
    "require_perm",
    "run_source",
    "source_bounds",
    "source_clock",
    "source_ops_error",
    "upstream_target",
    "upstream_target_rows",
    "validate_page",
    "validate_page_size",
    "verify_csrf",
    "window_since_day",
]
