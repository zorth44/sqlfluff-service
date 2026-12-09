"""Regression tests for live T0 worker feeds and degraded snapshot fallback."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import sqlalchemy as sa

from app.api.routers._shared import (
    worker_detail_feed,
    worker_pulse,
    workers_feed,
    workers_payload,
)
from app.clock import SourceClock, console_iso, utc_now
from app.source.budget import SourceUnavailableError
from app.source.engine import create_writable_sqlite_engine
from app.source.repo import SourceRepo
from app.source.schema import create_source_schema, linting_jobs, linting_tasks, worker_registry
from app.store import create_console_engine, init_console_store
from app.store.repos.read_model import ReadModelRepo

NOW = datetime(2026, 12, 9, 8, 0, 0)


class _ClockedSource(SourceRepo):
    def __init__(self, engine: Any, clock: SourceClock) -> None:
        super().__init__(engine)
        self._fixed_clock = clock

    def clock(self) -> SourceClock:
        return self._fixed_clock


class _BrokenSource:
    def clock(self) -> SourceClock:
        raise SourceUnavailableError("source down")

    def workers(self) -> list[dict[str, Any]]:  # pragma: no cover - must not run
        raise AssertionError("workers() must not be called when the clock fails")


class _Container:
    def __init__(self, source: Any, console_engine: Any) -> None:
        self.source_repo = source
        self.console_engine = console_engine
        self.repos = SimpleNamespace(read_model=ReadModelRepo(console_engine))


def _live_container() -> tuple[_Container, Any, SourceClock]:
    engine = create_writable_sqlite_engine("sqlite://")
    create_source_schema(engine)
    console_engine = create_console_engine("sqlite://")
    init_console_store(console_engine)
    utc = utc_now()
    clock = SourceClock(
        db_now=utc + timedelta(hours=8),
        db_utc_now=utc,
        session_tz="+08:00",
        global_tz="+08:00",
    )
    return _Container(_ClockedSource(engine, clock), console_engine), engine, clock


def _worker_row(
    worker_id: str,
    *,
    status: str,
    heartbeat_at: datetime,
    current_task_count: int = 0,
) -> dict[str, Any]:
    return {
        "worker_id": worker_id,
        "hostname": worker_id.split("_")[0],
        "pid": 1000,
        "status": status,
        "heartbeat_at": heartbeat_at,
        "current_task_count": current_task_count,
        "total_tasks_processed": 0,
        "started_at": heartbeat_at - timedelta(days=1),
        "stopped_at": heartbeat_at if status == "STOPPED" else None,
    }


def _task_row(
    task_id: str,
    *,
    status: str,
    claim_id: str | None,
    lease_expires_at: datetime | None,
) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "job_id": "job-0001",
        "status": status,
        "source_file_path": f"/tmp/{task_id}.sql",
        "claim_id": claim_id,
        "claimed_at": NOW - timedelta(minutes=5),
        "lease_expires_at": lease_expires_at,
        "started_at": NOW - timedelta(minutes=5),
        "created_at": NOW - timedelta(minutes=10),
        "updated_at": NOW,
    }


def test_live_workers_are_t0_even_beyond_1000_historical_rows() -> None:
    container, engine, clock = _live_container()
    try:
        dead = [
            _worker_row(
                f"aaa-dead-{index:04d}",
                status="DEAD",
                heartbeat_at=clock.db_now - timedelta(days=2),
            )
            for index in range(1001)
        ]
        live = [
            _worker_row(
                "worker-live-1",
                status="RUNNING",
                heartbeat_at=clock.db_now - timedelta(seconds=10),
                current_task_count=2,
            ),
            _worker_row(
                "worker-live-2",
                status="RUNNING",
                heartbeat_at=clock.db_now - timedelta(seconds=20),
            ),
            _worker_row(
                "worker-live-3",
                status="STOPPED",
                heartbeat_at=clock.db_now - timedelta(hours=1),
            ),
        ]
        with engine.begin() as conn:
            conn.execute(sa.insert(worker_registry), dead + live)
            conn.execute(
                sa.insert(linting_jobs),
                [
                    {
                        "job_id": "job-0001",
                        "status": "PROCESSING",
                        "submission_type": "SINGLE_FILE",
                        "source_path": "/tmp/job-0001.sql",
                        "dialect": "hive",
                        "user_id": "u1",
                        "product_name": "p1",
                        "created_at": NOW,
                        "updated_at": NOW,
                    }
                ],
            )
            conn.execute(
                sa.insert(linting_tasks),
                [
                    _task_row(
                        "task-running",
                        status="IN_PROGRESS",
                        claim_id="worker-live-1:token001",
                        lease_expires_at=clock.db_now + timedelta(seconds=600),
                    ),
                    _task_row(
                        "task-expired",
                        status="IN_PROGRESS",
                        claim_id="worker-live-1:token002",
                        lease_expires_at=clock.db_now - timedelta(seconds=60),
                    ),
                    _task_row(
                        "task-finished",
                        status="SUCCESS",
                        claim_id="worker-live-1:token003",
                        lease_expires_at=clock.db_now + timedelta(seconds=600),
                    ),
                ],
            )

        feed = workers_feed(container)
        assert feed.tier == "T0"
        assert feed.degraded is False
        by_id = {item["worker_id"]: item for item in feed.items}
        assert {"worker-live-1", "worker-live-2", "worker-live-3"} <= set(by_id)
        assert by_id["worker-live-1"]["state"] == "active"
        assert by_id["worker-live-1"]["heartbeat_age_s"] <= 30
        assert by_id["worker-live-2"]["state"] == "active"
        assert by_id["worker-live-3"]["state"] == "stopped"

        tasks = {task["task_id"]: task for task in by_id["worker-live-1"]["tasks"]}
        # Only genuinely IN_PROGRESS tasks appear; the stale SUCCESS claim does not.
        assert set(tasks) == {"task-running", "task-expired"}
        assert tasks["task-running"]["lease_remaining_s"] == 600
        assert tasks["task-expired"]["lease_remaining_s"] == -60
        assert by_id["worker-live-1"]["current_task_count"] == 2

        pulse = worker_pulse(container)
        assert pulse["active"] == 2
        assert pulse["stopped"] == 1
        assert pulse["total"] == 1000

        detail = worker_detail_feed(container, "worker-live-1")
        assert detail is not None
        assert detail.tier == "T0"
        assert {task["task_id"] for task in detail.worker["tasks"]} == {
            "task-running",
            "task-expired",
        }
        assert worker_detail_feed(container, "missing-worker") is None
        assert len(workers_payload(container)) == 1000
    finally:
        engine.dispose()


def test_degraded_feed_dedupes_snapshots_and_recomputes_state() -> None:
    console_engine = create_console_engine("sqlite://")
    init_console_store(console_engine)
    repo = ReadModelRepo(console_engine)
    observed_at = console_iso(utc_now())
    old_heartbeat = console_iso(utc_now() - timedelta(seconds=700))
    # Two writers recorded the same observed_at: MAX(id) must win, and the
    # stale stored state must be recomputed from the heartbeat age.
    repo.insert_worker_snapshot(
        "worker-a",
        state="active",
        observed_at=observed_at,
        status="RUNNING",
        heartbeat_at=old_heartbeat,
        current_task_count=1,
    )
    repo.insert_worker_snapshot(
        "worker-a",
        state="active",
        observed_at=observed_at,
        status="RUNNING",
        heartbeat_at=old_heartbeat,
        current_task_count=0,
    )
    repo.insert_worker_snapshot(
        "worker-b",
        state="active",
        observed_at=observed_at,
        status="STOPPED",
        heartbeat_at=console_iso(utc_now()),
    )
    try:
        container = _Container(None, console_engine)
        feed = workers_feed(container)
        assert feed.tier == "T1"
        assert feed.degraded is True
        assert len(feed.items) == 2
        by_id = {item["worker_id"]: item for item in feed.items}
        assert by_id["worker-a"]["state"] == "dead"
        assert by_id["worker-a"]["heartbeat_age_s"] >= 690
        assert by_id["worker-b"]["state"] == "stopped"
        # No source clock in degraded mode: never fake a lease countdown.
        assert all(task["lease_remaining_s"] is None for task in feed.items[0]["tasks"])
        assert worker_pulse(container)["dead"] == 1
        assert worker_pulse(container)["stopped"] == 1

        broken = _Container(_BrokenSource(), console_engine)
        broken_feed = workers_feed(broken)
        assert broken_feed.tier == "T1"
        assert len(broken_feed.items) == 2
    finally:
        console_engine.dispose()
