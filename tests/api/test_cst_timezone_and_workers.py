"""Regression tests for CST (+08:00) source clocks and live worker endpoints.

The read model stores source wall-clock timestamps.  When the source database
runs in CST, console UTC is eight hours behind, so every default window and
lease countdown must be anchored on ``db_now`` rather than ``utc_now()``.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from conftest import API  # type: ignore[import-not-found]
from fastapi.testclient import TestClient

from app.clock import SourceClock, console_iso, source_iso, utc_now
from app.config import Settings
from app.main import create_app
from app.services.rollup_service import RollupService
from app.source.engine import create_writable_sqlite_engine
from app.source.schema import create_source_schema, linting_jobs, linting_tasks, worker_registry

# Console UTC 17:00 == source wall clock 01:00 the next day (CST +08:00).
# Used by the rollup test so "today" is deterministic and far from the wall
# clock at test time.
UTC_NOW = datetime(2020, 1, 1, 17, 0, 0)
CST_NOW = datetime(2020, 1, 2, 1, 0, 0)


def _settings(tmp_path: Path, source_path: Path) -> Settings:
    return Settings(
        demo_mode=False,
        data_dir=tmp_path / "data",
        static_dir=tmp_path / "static",
        service_database_url=f"sqlite:///{source_path}",
        cookie_secure=False,
        auth_mode="none",
        log_level="WARNING",
        poll_interval_seconds=3600,
        rollup_interval_seconds=3600,
        worker_snapshot_interval_seconds=3600,
        health_poll_interval_seconds=3600,
        _env_file=None,
    )


@pytest.fixture()
def cst_clock() -> SourceClock:
    # Relative to the real console clock so a "recent" CST row is always ahead
    # of console utc_now() regardless of when the test runs.
    utc = utc_now().replace(microsecond=0)
    return SourceClock(
        db_now=utc + timedelta(hours=8),
        db_utc_now=utc,
        session_tz="+08:00",
        global_tz="+08:00",
    )


def _empty_source(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_writable_sqlite_engine(f"sqlite:///{path}")
    try:
        create_source_schema(engine)
    finally:
        engine.dispose()


@contextlib.contextmanager
def _app_client(tmp_path: Path, source_path: Path) -> Iterator[TestClient]:
    app = create_app(_settings(tmp_path, source_path))
    with TestClient(app) as client:
        yield client


def _job_values(
    job_id: str,
    *,
    row_id: int,
    status: str,
    created_at: str,
    product_name: str = "p1",
) -> dict[str, Any]:
    return {
        "job_id": job_id,
        "src_row_id": row_id,
        "status": status,
        "submission_type": "SINGLE_FILE",
        "dialect": "hive",
        "user_id": "u1",
        "product_name": product_name,
        "source_path": f"/tmp/{job_id}.sql",
        "src_created_at": created_at,
        "src_updated_at": created_at,
        "is_terminal": 1,
    }


def _task_values(
    task_id: str,
    *,
    job_id: str,
    status: str,
    created_at: str,
    failure_class: str | None = None,
) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "job_id": job_id,
        "status": status,
        "file_name": f"{task_id}.sql",
        "source_file_path": f"/tmp/{task_id}.sql",
        "failure_class": failure_class,
        "error_message": "SQL 分析超时 timeout after 30s"
        if failure_class == "TIMEOUT"
        else None,
        "src_created_at": created_at,
        "src_updated_at": created_at,
    }


# ---------------------------------------------------------------------------
# CST windows: jobs / failures / explorer / rollups
# ---------------------------------------------------------------------------
def test_cst_newest_rows_are_returned_by_jobs_failures_and_explorer(
    tmp_path: Path, cst_clock: SourceClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_path = tmp_path / "source.db"
    _empty_source(source_path)
    with _app_client(tmp_path, source_path) as client:
        container = client.app.state.container
        assert container.source_repo is not None
        monkeypatch.setattr(container.source_repo, "clock", lambda: cst_clock)

        cst_now = cst_clock.db_now
        # Every wall-clock value below is derived from the patched source clock;
        # ``recent`` and ``boundary`` sit ahead of console utc_now(), exactly the
        # rows the old end=utc_now() cutoff hid.
        recent = source_iso(cst_now - timedelta(minutes=30))
        boundary = source_iso(cst_now - timedelta(days=7) + timedelta(hours=1))
        too_old = source_iso(cst_now - timedelta(days=7) - timedelta(hours=1))
        ancient = source_iso(cst_now - timedelta(days=40))
        container.repos.read_model.upsert_jobs_bulk(
            [
                _job_values("job-recent", row_id=4, status="FAILED", created_at=recent),
                _job_values(
                    "job-boundary", row_id=3, status="FAILED", created_at=boundary
                ),
                _job_values("job-too-old", row_id=2, status="FAILED", created_at=too_old),
                _job_values("job-ancient", row_id=1, status="FAILED", created_at=ancient),
            ]
        )
        container.repos.read_model.upsert_tasks_bulk(
            [
                _task_values(
                    "task-failure",
                    job_id="job-recent",
                    status="FAILURE",
                    created_at=recent,
                    failure_class="TIMEOUT",
                ),
                _task_values(
                    "task-boundary",
                    job_id="job-boundary",
                    status="FAILURE",
                    created_at=boundary,
                    failure_class="TIMEOUT",
                ),
                _task_values(
                    "task-too-old",
                    job_id="job-too-old",
                    status="FAILURE",
                    created_at=too_old,
                    failure_class="TIMEOUT",
                ),
            ]
        )

        jobs = client.get(f"{API}/jobs", params={"page_size": 50})
        assert jobs.status_code == 200, jobs.text
        job_ids = {item["job_id"] for item in jobs.json()["items"]}
        assert {"job-recent", "job-boundary"} <= job_ids
        assert "job-ancient" not in job_ids
        # The corrected 7-day window is exactly db_now-7d: an 8h-misaligned
        # lower bound would have pulled this one in.
        assert "job-too-old" not in job_ids

        # An explicit Z bound is a UTC instant: db_now+8h in the +08:00 source
        # is ahead of every seeded wall time, so nothing matches.
        aware_bound = console_iso(cst_clock.db_utc_now + timedelta(hours=8))
        bounded = client.get(
            f"{API}/jobs",
            params={"created_from": aware_bound, "page_size": 50},
        )
        assert bounded.status_code == 200, bounded.text
        assert bounded.json()["items"] == []

        failures = client.get(f"{API}/failures", params={"page_size": 50})
        assert failures.status_code == 200, failures.text
        failure_ids = {item["task_id"] for item in failures.json()["items"]}
        assert failure_ids == {"task-failure", "task-boundary"}

        summary = client.get(f"{API}/failures/summary", params={"window": "7d"})
        assert summary.status_code == 200, summary.text
        assert summary.json()["by_class"].get("TIMEOUT") == 2

        explorer = client.get(
            f"{API}/explorer/tasks", params={"page_size": 50, "window_days": 7}
        )
        assert explorer.status_code == 200, explorer.text
        explorer_ids = {item["task_id"] for item in explorer.json()["items"]}
        assert {"task-failure", "task-boundary"} <= explorer_ids
        assert "task-too-old" not in explorer_ids


def test_rollup_computes_todays_cst_bucket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixed_clock = SourceClock(
        db_now=CST_NOW,
        db_utc_now=UTC_NOW,
        session_tz="+08:00",
        global_tz="+08:00",
    )
    source_path = tmp_path / "source.db"
    _empty_source(source_path)
    with _app_client(tmp_path, source_path) as client:
        container = client.app.state.container
        monkeypatch.setattr(container.source_repo, "clock", lambda: fixed_clock)
        container.repos.read_model.upsert_jobs_bulk(
            [
                _job_values(
                    "job-today",
                    row_id=1,
                    status="COMPLETED",
                    created_at="2020-01-02T00:30:00.000000",
                )
            ]
        )

        result = RollupService(
            container.settings, container.repos, source=container.source_repo
        ).run_once(days=1)
        # The source calendar day is 2020-01-02 while console UTC is 2020-01-01.
        assert "2020-01-02" in result["days"]
        points = container.repos.rollups.trends(since_day="2020-01-02")
        by_day = {point["day"]: point for point in points}
        assert "2020-01-02" in by_day
        assert by_day["2020-01-02"]["jobs"] >= 1
        assert "2020-01-01" not in result["days"]


# ---------------------------------------------------------------------------
# Live T0 workers over the HTTP API
# ---------------------------------------------------------------------------
def _live_cst_clock() -> SourceClock:
    utc = utc_now().replace(microsecond=0)
    return SourceClock(
        db_now=utc + timedelta(hours=8),
        db_utc_now=utc,
        session_tz="+08:00",
        global_tz="+08:00",
    )


def test_workers_endpoints_use_live_registry_and_db_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_path = tmp_path / "source.db"
    _empty_source(source_path)
    clock = _live_cst_clock()
    cst = clock.db_now
    engine = create_writable_sqlite_engine(f"sqlite:///{source_path}")
    try:
        with engine.begin() as conn:
            conn.execute(
                sa.insert(worker_registry),
                [
                    {
                        "worker_id": "worker-live-1",
                        "hostname": "node-1",
                        "pid": 11,
                        "status": "RUNNING",
                        "heartbeat_at": cst - timedelta(seconds=10),
                        "current_task_count": 2,
                        "total_tasks_processed": 100,
                        "started_at": cst - timedelta(days=1),
                    },
                    {
                        "worker_id": "worker-live-2",
                        "hostname": "node-2",
                        "pid": 12,
                        "status": "RUNNING",
                        "heartbeat_at": cst - timedelta(seconds=25),
                        "current_task_count": 0,
                        "total_tasks_processed": 90,
                        "started_at": cst - timedelta(days=1),
                    },
                ],
            )
            conn.execute(
                sa.insert(linting_jobs),
                [
                    {
                        "job_id": "job-live",
                        "status": "PROCESSING",
                        "submission_type": "SINGLE_FILE",
                        "source_path": "/tmp/job-live.sql",
                        "dialect": "hive",
                        "user_id": "u1",
                        "product_name": "p1",
                        "created_at": cst - timedelta(minutes=10),
                        "updated_at": cst,
                    }
                ],
            )
            conn.execute(
                sa.insert(linting_tasks),
                [
                    {
                        "task_id": "task-live-1",
                        "job_id": "job-live",
                        "status": "IN_PROGRESS",
                        "source_file_path": "/tmp/task-live-1.sql",
                        "claim_id": "worker-live-1:token001",
                        "claimed_at": cst - timedelta(minutes=5),
                        "lease_expires_at": cst + timedelta(seconds=600),
                        "started_at": cst - timedelta(minutes=5),
                        "created_at": cst - timedelta(minutes=10),
                        "updated_at": cst,
                    },
                    {
                        "task_id": "task-live-2",
                        "job_id": "job-live",
                        "status": "IN_PROGRESS",
                        "source_file_path": "/tmp/task-live-2.sql",
                        "claim_id": "worker-live-1:token002",
                        "claimed_at": cst - timedelta(minutes=4),
                        "lease_expires_at": cst + timedelta(seconds=300),
                        "started_at": cst - timedelta(minutes=4),
                        "created_at": cst - timedelta(minutes=9),
                        "updated_at": cst,
                    },
                    {
                        "task_id": "task-ghost",
                        "job_id": "job-live",
                        "status": "SUCCESS",
                        "source_file_path": "/tmp/task-ghost.sql",
                        "claim_id": "worker-live-1:token003",
                        "claimed_at": cst - timedelta(minutes=30),
                        "lease_expires_at": cst + timedelta(hours=4),
                        "started_at": cst - timedelta(minutes=30),
                        "finished_at": cst - timedelta(minutes=1),
                        "created_at": cst - timedelta(minutes=40),
                        "updated_at": cst - timedelta(minutes=1),
                    },
                ],
            )
            # Mark the source writes durable for the read-only engine pool.
    finally:
        engine.dispose()

    with _app_client(tmp_path, source_path) as client:
        container = client.app.state.container
        assert container.source_repo is not None
        monkeypatch.setattr(container.source_repo, "clock", lambda: clock)

        workers = client.get(f"{API}/workers")
        assert workers.status_code == 200, workers.text
        body = workers.json()
        assert body["freshness"]["tier"] == "T0"
        by_id = {item["worker_id"]: item for item in body["items"]}
        assert by_id["worker-live-1"]["state"] == "active"
        assert by_id["worker-live-1"]["heartbeat_age_s"] <= 30
        assert by_id["worker-live-2"]["state"] == "active"
        tasks = {task["task_id"]: task for task in by_id["worker-live-1"]["tasks"]}
        assert set(tasks) == {"task-live-1", "task-live-2"}
        # CST wall-clock lease minus CST db_now, never +28,800 s of inflation.
        assert tasks["task-live-1"]["lease_remaining_s"] == 600
        assert tasks["task-live-2"]["lease_remaining_s"] == 300

        detail = client.get(f"{API}/workers/worker-live-1")
        assert detail.status_code == 200, detail.text
        assert detail.json()["worker"]["state"] == "active"
        assert {
            task["task_id"] for task in detail.json()["worker"]["tasks"]
        } == {"task-live-1", "task-live-2"}

        pulse = client.get(f"{API}/pulse/overview")
        assert pulse.status_code == 200, pulse.text
        assert pulse.json()["workers"]["active"] == 2


def test_degraded_workers_fall_back_to_deduped_snapshots(
    degraded_client: TestClient,
) -> None:
    container = degraded_client.app.state.container
    observed_at = console_iso(utc_now())
    old_heartbeat = console_iso(utc_now() - timedelta(seconds=700))
    container.repos.read_model.insert_worker_snapshot(
        "worker-a",
        state="active",
        observed_at=observed_at,
        status="RUNNING",
        heartbeat_at=old_heartbeat,
    )
    container.repos.read_model.insert_worker_snapshot(
        "worker-a",
        state="active",
        observed_at=observed_at,
        status="RUNNING",
        heartbeat_at=old_heartbeat,
    )
    container.repos.read_model.insert_worker_snapshot(
        "worker-b",
        state="active",
        observed_at=observed_at,
        status="STOPPED",
        heartbeat_at=console_iso(utc_now()),
    )

    response = degraded_client.get(f"{API}/workers")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["degraded"] is True
    assert body["freshness"]["tier"] == "T1"
    assert [item["worker_id"] for item in body["items"]] == [
        "worker-a",
        "worker-b",
    ]
    by_id = {item["worker_id"]: item for item in body["items"]}
    assert by_id["worker-a"]["state"] == "dead"
    assert by_id["worker-b"]["state"] == "stopped"

    pulse = degraded_client.get(f"{API}/pulse/overview")
    assert pulse.status_code == 200, pulse.text
    assert pulse.json()["workers"]["dead"] == 1
    assert pulse.json()["workers"]["stopped"] == 1
