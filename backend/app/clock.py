"""Clock helpers implementing the mandatory three-clock policy (§1.4, I3/I4).

Console timestamps are naive UTC rendered as ``YYYY-MM-DDTHH:MM:SS.ffffffZ``.
Source-copied timestamps are naive wall times rendered without ``Z`` and are
always compared with source ``db_now`` — never with console ``utc_now()``.
Durations are computed here (Python), never in SQL.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

CLOCK_SKEW_THRESHOLD_S = 120.0

# Worker liveness thresholds shared by the poller, snapshot loop and API
# (``active`` <= 90 s, ``silent`` 90-600 s, ``dead`` > 600 s).
WORKER_ACTIVE_AGE_S = 90
WORKER_SILENT_AGE_S = 600

WorkerState = Literal["active", "silent", "dead", "stopped"]

ClockVerdict = Literal["ok", "skew_detected", "unknown"]


def utc_now() -> datetime:
    """Console clock: aware-UTC now, returned as naive UTC with microseconds."""
    return datetime.now(UTC).replace(tzinfo=None)


def utc_now_iso() -> str:
    """Console clock as the canonical API/DB string."""
    return console_iso(utc_now())


def console_iso(value: datetime | None) -> str:
    """Render a console timestamp: ``YYYY-MM-DDTHH:MM:SS.ffffffZ``."""
    if value is None:
        raise ValueError("console_iso() requires a datetime")
    return f"{_as_naive_utc(value).strftime('%Y-%m-%dT%H:%M:%S.%f')}Z"


def source_iso(value: datetime) -> str:
    """Render a source-copied timestamp: naive wall time, no ``Z``."""
    return value.replace(tzinfo=None).strftime("%Y-%m-%dT%H:%M:%S.%f")


def _as_naive_utc(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def parse_ts(value: str | datetime | None) -> datetime | None:
    """Parse ISO-8601 (with ``Z`` or offset) or a datetime into naive UTC.

    Source timestamps are wall times without an offset; they are returned
    unchanged (naive).  This helper is for sorting/display only — comparisons
    must use the matching clock family from §1.4.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return _as_naive_utc(value)
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    return _as_naive_utc(parsed)


def parse_console_ts(value: str | datetime | None) -> datetime | None:
    return parse_ts(value)


def parse_source_ts(value: str | datetime | None) -> datetime | None:
    return parse_ts(value)


def add_seconds(value: datetime, seconds: float) -> datetime:
    return value + timedelta(seconds=seconds)


def ms_between(later: datetime | None, earlier: datetime | None) -> int | None:
    """Return ``later - earlier`` in whole milliseconds (may be negative)."""
    if later is None or earlier is None:
        return None
    return int((later - earlier).total_seconds() * 1000)


def s_between(later: datetime | None, earlier: datetime | None) -> int | None:
    if later is None or earlier is None:
        return None
    return int((later - earlier).total_seconds())


# ---------------------------------------------------------------------------
# Derived durations — names mirror the canonical KPI definitions.
# ---------------------------------------------------------------------------


def queue_wait_ms(started_at: datetime | None, created_at: datetime | None) -> int | None:
    """DB clock: ``started_at - created_at``."""
    return ms_between(started_at, created_at)


def processing_ms(updated_at: datetime | None, started_at: datetime | None) -> int | None:
    """DB clock: ``updated_at - started_at``.  Never ``finished_at - started_at``."""
    return ms_between(updated_at, started_at)


def total_latency_ms(updated_at: datetime | None, created_at: datetime | None) -> int | None:
    """DB clock: ``updated_at - created_at``."""
    return ms_between(updated_at, created_at)


def lease_remaining_s(lease_expires_at: datetime | None, db_now: datetime | None) -> int | None:
    """DB clock: ``lease_expires_at - db_now`` (negative once expired)."""
    return s_between(lease_expires_at, db_now)


def next_attempt_in_s(next_attempt_at: datetime | None, db_now: datetime | None) -> int | None:
    """DB clock: ``next_attempt_at - db_now`` (negative once claimable)."""
    return s_between(next_attempt_at, db_now)


def heartbeat_age_s(
    heartbeat_at: datetime | None, console_now: datetime | None = None
) -> int | None:
    """Python-UTC clock: ``console_utc_now - heartbeat_at``."""
    now = console_now or utc_now()
    return s_between(now, heartbeat_at)


def heartbeat_reference_now(
    heartbeat_at: datetime | None,
    *,
    console_now: datetime | None = None,
    db_now: datetime | None = None,
    db_utc_now: datetime | None = None,
) -> datetime:
    """Return "now" in the clock family that stamped ``heartbeat_at``.

    ``sqlfluff-service`` workers write ``datetime.utcnow()``, so heartbeats are
    normally compared with ``db_utc_now`` (or the console UTC clock).  A
    misconfigured host — or a DB default such as ``CURRENT_TIMESTAMP(6)`` —
    can instead store DB wall-clock time (``db_now``, e.g. CST +08:00).

    A UTC heartbeat can never be hours *ahead* of the source UTC clock, so a
    heartbeat that is more than the skew threshold ahead of ``db_utc_now`` and
    within a plausible distance of ``db_now`` belongs to the DB wall-clock
    family.  Comparing it with ``db_now`` keeps a dead CST worker from looking
    permanently ``active`` (negative age clamped to zero) for eight hours.
    """
    utc_reference = db_utc_now or (console_now or utc_now())
    if heartbeat_at is None or db_now is None or db_utc_now is None:
        return utc_reference
    offset_s = (db_now - db_utc_now).total_seconds()
    if abs(offset_s) <= CLOCK_SKEW_THRESHOLD_S:
        return utc_reference
    ahead_s = (heartbeat_at - db_utc_now).total_seconds()
    if offset_s > 0 and ahead_s > CLOCK_SKEW_THRESHOLD_S:
        # ``heartbeat_at`` is in the DB-wall-clock family only if it sits in a
        # plausible window around ``db_now`` (two offsets of headroom covers a
        # worker that died while the DB clock is ahead).
        behind_s = (db_now - heartbeat_at).total_seconds()
        if behind_s <= max(abs(offset_s) * 2, 3600.0):
            return db_now
    return utc_reference


def worker_heartbeat_age_s(
    heartbeat_at: datetime | None,
    *,
    console_now: datetime | None = None,
    db_now: datetime | None = None,
    db_utc_now: datetime | None = None,
) -> int | None:
    """Heartbeat age using the clock family that wrote the heartbeat."""
    if heartbeat_at is None:
        return None
    reference = heartbeat_reference_now(
        heartbeat_at,
        console_now=console_now,
        db_now=db_now,
        db_utc_now=db_utc_now,
    )
    return s_between(reference, heartbeat_at)


def classify_worker_state(
    status: str | None,
    heartbeat_at: datetime | None,
    *,
    stopped: bool = False,
    console_now: datetime | None = None,
    db_now: datetime | None = None,
    db_utc_now: datetime | None = None,
) -> WorkerState:
    """Single worker-state classifier shared by poller, lifespan and API.

    ``STOPPED``/``DEAD`` status wins over heartbeat age; everything else is
    derived from the heartbeat age so a stale pre-computed snapshot state can
    never leak into a live response.
    """
    normalized = str(status or "").upper()
    if stopped or normalized == "STOPPED":
        return "stopped"
    if normalized == "DEAD":
        return "dead"
    age = worker_heartbeat_age_s(
        heartbeat_at,
        console_now=console_now,
        db_now=db_now,
        db_utc_now=db_utc_now,
    )
    if age is None:
        return "dead"
    if age <= WORKER_ACTIVE_AGE_S:
        return "active"
    if age <= WORKER_SILENT_AGE_S:
        return "silent"
    return "dead"


def finalizing_age_s(db_now: datetime | None, last_task_updated_at: datetime | None) -> int | None:
    """DB clock: ``db_now - last_task_updated_at``."""
    return s_between(db_now, last_task_updated_at)


# ---------------------------------------------------------------------------
# Source clock + skew canary
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SourceClock:
    """One source-clock sample fetched once per request/poll."""

    db_now: datetime
    db_utc_now: datetime | None = None
    session_tz: str | None = None
    global_tz: str | None = None
    fetched_at: datetime = field(default_factory=utc_now)

    def drift_ms(self) -> int | None:
        """Console UTC minus source UTC at fetch time."""
        if self.db_utc_now is None:
            return None
        return ms_between(self.fetched_at, self.db_utc_now)

    def verdict(self) -> ClockVerdict:
        drift = self.drift_ms()
        if drift is None:
            return "unknown"
        return "skew_detected" if abs(drift) > CLOCK_SKEW_THRESHOLD_S * 1000 else "ok"


@dataclass(frozen=True, slots=True)
class ClockCanary:
    checked: int
    negative_durations: int
    detected_offset_s: float | None
    samples: int
    verdict: ClockVerdict

    def to_dict(self) -> dict[str, object]:
        return {
            "checked": self.checked,
            "negative_durations": self.negative_durations,
            "detected_offset_s": self.detected_offset_s,
            "samples": self.samples,
            "verdict": self.verdict,
        }


def compute_skew_canary(
    offsets_s: list[float] | tuple[float, ...],
    *,
    negative_durations: int = 0,
    threshold_s: float = CLOCK_SKEW_THRESHOLD_S,
) -> ClockCanary:
    """Canary: median(updated_at - finished_at) over recent SUCCESS tasks.

    ``|median| > 120 s`` or any negative duration ⇒ ``skew_detected``.
    """
    samples = len(offsets_s)
    if samples == 0:
        return ClockCanary(
            checked=0,
            negative_durations=negative_durations,
            detected_offset_s=None,
            samples=0,
            verdict="skew_detected" if negative_durations else "unknown",
        )
    median = float(statistics.median(offsets_s))
    verdict: ClockVerdict = (
        "skew_detected" if negative_durations > 0 or abs(median) > threshold_s else "ok"
    )
    return ClockCanary(
        checked=samples,
        negative_durations=negative_durations,
        detected_offset_s=round(median, 3),
        samples=samples,
        verdict=verdict,
    )


__all__ = [
    "CLOCK_SKEW_THRESHOLD_S",
    "ClockCanary",
    "ClockVerdict",
    "SourceClock",
    "WORKER_ACTIVE_AGE_S",
    "WORKER_SILENT_AGE_S",
    "WorkerState",
    "add_seconds",
    "classify_worker_state",
    "compute_skew_canary",
    "console_iso",
    "finalizing_age_s",
    "heartbeat_age_s",
    "heartbeat_reference_now",
    "lease_remaining_s",
    "ms_between",
    "next_attempt_in_s",
    "parse_console_ts",
    "parse_source_ts",
    "parse_ts",
    "processing_ms",
    "queue_wait_ms",
    "s_between",
    "source_iso",
    "total_latency_ms",
    "utc_now",
    "utc_now_iso",
    "worker_heartbeat_age_s",
]
