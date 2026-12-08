"""Query budget, slow-query logging and circuit breaker for the source layer (§5.3, §5.5).

Every source statement goes through :meth:`QueryBudget.run`, which:

* applies the MySQL ``MAX_EXECUTION_TIME`` hint;
* enforces the row cap and the statement deadline;
* records statements slower than 500 ms to ``slow_query_log``;
* feeds the circuit breaker (3 consecutive failures or 5 consecutive statements
  over 1.5 s open it for 60 s; a half-open ``clock`` probe closes it).
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from ..config import Settings
from ..constants import (
    SLOW_QUERY_THRESHOLD_MS,
    SOURCE_MAX_EXECUTION_MS,
    SOURCE_STATEMENT_TIMEOUT_S,
)
from ..logging import redact
from ..store.repos.diagnostics import DiagnosticsRepo
from .dialect import apply_statement_hint, clock_statement, dialect_name
from .guard import SourceWriteAttempt

logger = logging.getLogger(__name__)


class SourceError(Exception):
    """Base class for source-layer failures."""


class SourceUnavailableError(SourceError):
    """The source cannot be reached (connection/operational failure)."""


class SourceQueryError(SourceError):
    """The source rejected a statement for a non-connectivity reason."""


class SourceTimeoutError(SourceError):
    """A source statement exceeded its deadline."""


class SourceBudgetExceededError(SourceError):
    """A source call exceeded the configured row/statement budget."""


class CircuitOpenError(SourceUnavailableError):
    """The circuit breaker is open; the source is intentionally not called."""


class BreakerState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass(frozen=True, slots=True)
class QueryResult:
    name: str
    rows: list[dict[str, Any]]
    row_count: int
    duration_ms: int
    truncated: bool

    def first(self) -> dict[str, Any] | None:
        return self.rows[0] if self.rows else None

    def scalar(self, key: str, default: Any = None) -> Any:
        row = self.first()
        return row.get(key, default) if row is not None else default


class CircuitBreaker:
    """Small thread-safe circuit breaker (single-process, I11)."""

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        slow_threshold_s: float = 1.5,
        slow_limit: int = 5,
        open_seconds: float = 60.0,
        time_source: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failure_threshold = max(1, int(failure_threshold))
        self.slow_threshold_s = float(slow_threshold_s)
        self.slow_limit = max(1, int(slow_limit))
        self.open_seconds = float(open_seconds)
        self._now = time_source
        self._lock = threading.Lock()
        self._state = BreakerState.CLOSED
        self._failures = 0
        self._slow_streak = 0
        self._opened_at: float | None = None
        self._probe_in_flight = False

    @property
    def state(self) -> BreakerState:
        with self._lock:
            return self._state

    @property
    def is_open(self) -> bool:
        return self.state is BreakerState.OPEN

    def allow(self) -> bool:
        with self._lock:
            if self._state is BreakerState.CLOSED:
                return True
            now = self._now()
            if self._state is BreakerState.OPEN:
                opened_at = self._opened_at or now
                if now - opened_at >= self.open_seconds:
                    self._state = BreakerState.HALF_OPEN
                    self._probe_in_flight = True
                    return True
                return False
            # HALF_OPEN: exactly one probe at a time.
            if not self._probe_in_flight:
                self._probe_in_flight = True
                return True
            return False

    def record_success(self, duration_s: float) -> None:
        with self._lock:
            if self._state is BreakerState.HALF_OPEN:
                self._state = BreakerState.CLOSED
                self._failures = 0
                self._slow_streak = 0
                self._opened_at = None
                self._probe_in_flight = False
                return
            if self._state is BreakerState.OPEN:
                return
            self._failures = 0
            if duration_s > self.slow_threshold_s:
                self._slow_streak += 1
                if self._slow_streak >= self.slow_limit:
                    self._open_locked()
            else:
                self._slow_streak = 0

    def record_failure(self) -> None:
        with self._lock:
            if self._state is BreakerState.HALF_OPEN:
                self._open_locked()
                return
            if self._state is BreakerState.OPEN:
                return
            self._failures += 1
            self._slow_streak = 0
            if self._failures >= self.failure_threshold:
                self._open_locked()

    def reset(self) -> None:
        with self._lock:
            self._state = BreakerState.CLOSED
            self._failures = 0
            self._slow_streak = 0
            self._opened_at = None
            self._probe_in_flight = False

    def _open_locked(self) -> None:
        self._state = BreakerState.OPEN
        self._opened_at = self._now()
        self._probe_in_flight = False
        self._slow_streak = 0
        self._failures = 0

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            remaining: float | None = None
            if self._state is BreakerState.OPEN and self._opened_at is not None:
                remaining = max(0.0, self.open_seconds - (self._now() - self._opened_at))
            return {
                "state": self._state.value,
                "failures": self._failures,
                "slow_streak": self._slow_streak,
                "open_seconds": self.open_seconds,
                "reopen_in_s": round(remaining, 3) if remaining is not None else None,
            }


_TIMEOUT_MARKERS = ("max_execution_time", "timeout", "timed out", "超时")


def _is_timeout_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    if any(marker in text for marker in _TIMEOUT_MARKERS):
        return True
    original = getattr(exc, "orig", None)
    args: tuple[Any, ...] = tuple(getattr(original, "args", ()) or ())
    return bool(args) and args[0] == 3024  # MySQL ER_QUERY_TIMEOUT


def _is_connection_error(exc: BaseException) -> bool:
    if isinstance(
        exc,
        (
            sa.exc.OperationalError,
            sa.exc.InterfaceError,
            sa.exc.DisconnectionError,
            sa.exc.DBAPIError,
        ),
    ):
        # A syntactically invalid statement is also OperationalError; only the
        # connection-flavoured subclasses should mark the source unavailable.
        return isinstance(exc, (sa.exc.InterfaceError, sa.exc.DisconnectionError)) or (
            isinstance(exc, sa.exc.OperationalError) and not _is_timeout_error(exc)
        )
    return False


class QueryBudget:
    """Run every source statement inside the budget/breaker envelope."""

    def __init__(
        self,
        engine: Engine,
        *,
        settings: Settings | None = None,
        diagnostics: DiagnosticsRepo | None = None,
        tier: str = "SOURCE",
        breaker: CircuitBreaker | None = None,
        dialect: str | None = None,
        max_execution_ms: int | None = None,
        statement_timeout_s: float | None = None,
        slow_threshold_ms: int = SLOW_QUERY_THRESHOLD_MS,
    ) -> None:
        self.engine = engine
        self.dialect = dialect or dialect_name(engine)
        self.tier = tier
        self.diagnostics = diagnostics
        self.max_execution_ms = int(
            max_execution_ms
            if max_execution_ms is not None
            else (
                settings.source_max_execution_ms
                if settings is not None
                else SOURCE_MAX_EXECUTION_MS
            )
        )
        self.statement_timeout_s = float(
            statement_timeout_s
            if statement_timeout_s is not None
            else (
                settings.source_statement_timeout_s
                if settings is not None
                else SOURCE_STATEMENT_TIMEOUT_S
            )
        )
        self.slow_threshold_ms = int(slow_threshold_ms)
        self.breaker = breaker or CircuitBreaker()

    # --- execution --------------------------------------------------------
    def run(
        self,
        name: str,
        statement: sa.Select[Any],
        params: Mapping[str, Any] | None = None,
        *,
        max_rows: int | None = None,
        endpoint: str | None = None,
        request_id: str | None = None,
        timeout_s: float | None = None,
    ) -> QueryResult:
        if not self.breaker.allow():
            raise CircuitOpenError("source circuit breaker is open")
        hinted = apply_statement_hint(
            statement, self.dialect, max_execution_ms=self.max_execution_ms
        )
        deadline = float(timeout_s or self.statement_timeout_s)
        started = time.perf_counter()
        try:
            with self.engine.connect() as conn:
                result = conn.execute(hinted, dict(params or {}))
                if max_rows is not None:
                    fetched = result.fetchmany(int(max_rows) + 1)
                    truncated = len(fetched) > max_rows
                    rows = [dict(row._mapping) for row in fetched[: int(max_rows)]]
                else:
                    rows = [dict(row._mapping) for row in result.fetchall()]
                    truncated = False
        except SourceWriteAttempt:
            self.breaker.record_failure()
            raise
        except sa.exc.SQLAlchemyError as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            self.breaker.record_failure()
            self._log_failure(name, exc, duration_ms)
            message = redact(f"{type(exc).__name__}: {exc}")
            if _is_timeout_error(exc):
                raise SourceTimeoutError(message) from exc
            if _is_connection_error(exc):
                raise SourceUnavailableError(message) from exc
            raise SourceQueryError(message) from exc

        duration_s = time.perf_counter() - started
        duration_ms = int(duration_s * 1000)
        self.breaker.record_success(duration_s)
        self._record_slow(
            name=name,
            duration_ms=duration_ms,
            row_count=len(rows),
            endpoint=endpoint,
            request_id=request_id,
        )
        if duration_s > deadline:
            raise SourceTimeoutError(
                f"source statement {name!r} exceeded {deadline:.1f}s "
                f"(took {duration_s:.2f}s)"
            )
        return QueryResult(
            name=name,
            rows=rows,
            row_count=len(rows),
            duration_ms=duration_ms,
            truncated=truncated,
        )

    async def run_async(
        self,
        name: str,
        statement: sa.Select[Any],
        params: Mapping[str, Any] | None = None,
        *,
        max_rows: int | None = None,
        endpoint: str | None = None,
        request_id: str | None = None,
        deadline_s: float | None = None,
    ) -> QueryResult:
        """Run with a true ``asyncio`` deadline around the blocking driver."""
        limit = float(deadline_s or self.statement_timeout_s)
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(
                    self.run,
                    name,
                    statement,
                    params,
                    max_rows=max_rows,
                    endpoint=endpoint,
                    request_id=request_id,
                    timeout_s=limit,
                ),
                timeout=limit,
            )
        except TimeoutError as exc:
            self.breaker.record_failure()
            raise SourceTimeoutError(
                f"source statement {name!r} exceeded the {limit:.1f}s deadline"
            ) from exc

    def probe(self) -> bool:
        """Half-open probe using the source ``clock`` statement."""
        try:
            self.run("clock_probe", clock_statement(self.dialect), max_rows=1)
        except SourceError:
            return False
        return True

    def note_poll_success(self) -> None:
        """A fully successful poll closes the breaker (§5.5 step 9)."""
        self.breaker.reset()

    # --- bookkeeping ------------------------------------------------------
    def _record_slow(
        self,
        *,
        name: str,
        duration_ms: int,
        row_count: int,
        endpoint: str | None,
        request_id: str | None,
    ) -> None:
        if duration_ms <= self.slow_threshold_ms or self.diagnostics is None:
            return
        try:
            self.diagnostics.record_slow_query(
                tier=self.tier,
                statement_name=name,
                duration_ms=duration_ms,
                row_count=row_count,
                endpoint=endpoint,
                request_id=request_id,
            )
        except Exception as exc:
            logger.warning("slow_query_log_failed", extra={"error": type(exc).__name__})

    @staticmethod
    def _log_failure(name: str, exc: BaseException, duration_ms: int) -> None:
        logger.warning(
            "source_query_failed",
            extra={
                "statement_name": name,
                "duration_ms": duration_ms,
                "error": redact(f"{type(exc).__name__}: {exc}"),
            },
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "dialect": self.dialect,
            "tier": self.tier,
            "statement_timeout_s": self.statement_timeout_s,
            "breaker": self.breaker.snapshot(),
        }


__all__ = [
    "BreakerState",
    "CircuitBreaker",
    "CircuitOpenError",
    "QueryBudget",
    "QueryResult",
    "SourceBudgetExceededError",
    "SourceError",
    "SourceQueryError",
    "SourceTimeoutError",
    "SourceUnavailableError",
]
