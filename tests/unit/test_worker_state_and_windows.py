"""Regression tests for worker clock alignment and source-clock time windows."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.api.deps import source_bounds, window_since_day
from app.clock import (
    SourceClock,
    classify_worker_state,
    utc_now,
    worker_heartbeat_age_s,
)
from app.errors import ErrorCode, OpsError
from app.services.failure_service import failure_window_bounds
from app.services.job_service import job_bounds_default

# Console UTC 17:00 == source wall clock 01:00 the next day (CST +08:00).
UTC_NOW = datetime(2026, 12, 8, 17, 0, 0)
CST_NOW = datetime(2026, 12, 9, 1, 0, 0)


def _cst_clock() -> SourceClock:
    return SourceClock(
        db_now=CST_NOW,
        db_utc_now=UTC_NOW,
        session_tz="+08:00",
        global_tz="+08:00",
    )


# ---------------------------------------------------------------------------
# Worker state classification
# ---------------------------------------------------------------------------
def test_worker_state_thresholds_for_utc_heartbeats() -> None:
    now = utc_now()
    assert classify_worker_state("RUNNING", now - timedelta(seconds=10), console_now=now) == "active"
    assert classify_worker_state("RUNNING", now - timedelta(seconds=200), console_now=now) == "silent"
    assert classify_worker_state("RUNNING", now - timedelta(seconds=700), console_now=now) == "dead"
    assert classify_worker_state("RUNNING", None, console_now=now) == "dead"
    assert classify_worker_state("STOPPED", now, console_now=now) == "stopped"
    assert classify_worker_state("DEAD", now - timedelta(seconds=1), console_now=now) == "dead"
    assert (
        classify_worker_state(
            "RUNNING", now, stopped=True, console_now=now
        )
        == "stopped"
    )


def test_cst_stamped_heartbeats_use_db_wall_clock() -> None:
    utc = utc_now()
    db_now = utc + timedelta(hours=8)
    kwargs = {
        "console_now": utc,
        "db_now": db_now,
        "db_utc_now": utc,
    }
    # A fresh CST-stamped heartbeat is fresh, not eight hours in the future.
    assert worker_heartbeat_age_s(db_now - timedelta(seconds=30), **kwargs) == 30
    assert (
        classify_worker_state("RUNNING", db_now - timedelta(seconds=30), **kwargs)
        == "active"
    )
    # A CST-stamped heartbeat from an hour ago must be dead, never "active"
    # with a negative (clamped) age for the next eight hours.
    assert worker_heartbeat_age_s(db_now - timedelta(hours=1), **kwargs) == 3600
    assert (
        classify_worker_state("RUNNING", db_now - timedelta(hours=1), **kwargs)
        == "dead"
    )


def test_utc_heartbeats_are_unchanged_by_a_cst_source_clock() -> None:
    utc = utc_now()
    db_now = utc + timedelta(hours=8)
    kwargs = {
        "console_now": utc,
        "db_now": db_now,
        "db_utc_now": utc,
    }
    heartbeat = utc - timedelta(seconds=200)
    assert worker_heartbeat_age_s(heartbeat, **kwargs) == 200
    assert classify_worker_state("RUNNING", heartbeat, **kwargs) == "silent"


# ---------------------------------------------------------------------------
# source_bounds / window helpers
# ---------------------------------------------------------------------------
def test_source_bounds_default_window_anchors_on_db_now_with_open_end() -> None:
    start, end = source_bounds(None, None, clock=_cst_clock())
    assert start == "2026-12-02T01:00:00.000000"
    assert end is None


def test_source_bounds_converts_aware_bounds_to_source_wall_time() -> None:
    start, end = source_bounds(
        "2026-12-09T00:00:00.000Z",
        None,
        clock=_cst_clock(),
    )
    # 00:00Z is 08:00 in the +08:00 source wall clock.
    assert start == "2026-12-09T08:00:00.000000"
    assert end is None

    start, end = source_bounds(
        None,
        "2026-12-09T00:00:00.000Z",
        clock=_cst_clock(),
    )
    assert end == "2026-12-09T08:00:00.000000"
    assert start == "2026-12-02T08:00:00.000000"


def test_source_bounds_keeps_naive_wall_time_bounds_unchanged() -> None:
    start, end = source_bounds(
        "2026-12-08T22:00:00",
        "2026-12-09T01:00:00",
        clock=_cst_clock(),
    )
    assert start == "2026-12-08T22:00:00.000000"
    assert end == "2026-12-09T01:00:00.000000"


def test_source_bounds_still_validates_the_window() -> None:
    with pytest.raises(OpsError) as excinfo:
        source_bounds("2026-11-01T00:00:00", None, clock=_cst_clock())
    assert excinfo.value.code is ErrorCode.VALIDATION_ERROR

    with pytest.raises(OpsError):
        source_bounds(
            "2026-12-09T02:00:00", "2026-12-09T01:00:00", clock=_cst_clock()
        )


def test_window_helpers_use_the_source_calendar_date() -> None:
    clock = _cst_clock()
    # Console UTC is still 2026-12-08; the source day is already 2026-12-09.
    assert window_since_day(1, clock=clock) == "2026-12-09"
    assert window_since_day(7, clock=clock) == "2026-12-03"
    assert failure_window_bounds(7, clock=clock) == (
        "2026-12-02T01:00:00.000000",
        None,
    )
    assert job_bounds_default(reference_now=CST_NOW) == (
        "2026-12-02T01:00:00.000000",
        None,
    )
