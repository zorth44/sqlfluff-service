"""Regression tests for read-model ordering, dedupe and live worker ordering."""

from __future__ import annotations

from datetime import datetime, timedelta

import sqlalchemy as sa

from app.source.engine import create_writable_sqlite_engine
from app.source.repo import SourceRepo
from app.source.schema import create_source_schema, linting_jobs, worker_registry
from app.store import create_console_engine, init_console_store
from app.store.models import read_model_jobs
from app.store.repos.read_model import ReadModelRepo

NOW = datetime(2026, 12, 9, 8, 0, 0)


def _console_repo() -> ReadModelRepo:
    engine = create_console_engine("sqlite://")
    init_console_store(engine)
    return ReadModelRepo(engine)


def _job_row(job_id: str, *, created_at: datetime, status: str = "PROCESSING") -> dict[str, object]:
    return {
        "job_id": job_id,
        "src_row_id": int(job_id.rsplit("-", 1)[-1]),
        "status": status,
        "submission_type": "SINGLE_FILE",
        "dialect": "hive",
        "user_id": "u1",
        "product_name": "p1",
        "source_path": f"/tmp/{job_id}.sql",
        "src_created_at": created_at.strftime("%Y-%m-%dT%H:%M:%S.%f"),
        "src_updated_at": created_at.strftime("%Y-%m-%dT%H:%M:%S.%f"),
        "is_terminal": 1 if status in {"COMPLETED", "FAILED"} else 0,
    }


# ---------------------------------------------------------------------------
# latest_worker_snapshots
# ---------------------------------------------------------------------------
def test_latest_worker_snapshots_returns_one_row_per_worker_on_ties() -> None:
    repo = _console_repo()
    observed_at = "2026-12-09T08:00:00.000000Z"
    first_id = repo.insert_worker_snapshot(
        "worker-1",
        state="active",
        observed_at=observed_at,
        status="RUNNING",
        heartbeat_at=observed_at,
        current_task_count=1,
    )
    second_id = repo.insert_worker_snapshot(
        "worker-1",
        state="dead",
        observed_at=observed_at,
        status="RUNNING",
        heartbeat_at=observed_at,
        current_task_count=0,
    )
    repo.insert_worker_snapshot(
        "worker-2",
        state="stopped",
        observed_at=observed_at,
        status="STOPPED",
        heartbeat_at=observed_at,
    )

    rows = repo.latest_worker_snapshots()
    assert [row["worker_id"] for row in rows] == ["worker-1", "worker-2"]
    worker_one = next(row for row in rows if row["worker_id"] == "worker-1")
    assert second_id > first_id
    assert worker_one["id"] == second_id
    assert worker_one["state"] == "dead"


# ---------------------------------------------------------------------------
# Source query ordering
# ---------------------------------------------------------------------------
def test_workers_query_prioritizes_running_over_historical_rows() -> None:
    engine = create_writable_sqlite_engine("sqlite://")
    create_source_schema(engine)
    dead_rows = [
        {
            "worker_id": f"aaa-dead-{index:04d}",
            "hostname": "dead-host",
            "pid": index,
            "status": "DEAD",
            "heartbeat_at": NOW - timedelta(days=2),
            "current_task_count": 0,
            "total_tasks_processed": 0,
            "started_at": NOW - timedelta(days=3),
        }
        for index in range(1001)
    ]
    live_rows = [
        {
            "worker_id": "zzz-live-01",
            "hostname": "live-host",
            "pid": 9001,
            "status": "RUNNING",
            "heartbeat_at": NOW - timedelta(seconds=20),
            "current_task_count": 2,
            "total_tasks_processed": 10,
            "started_at": NOW - timedelta(days=1),
        },
        {
            "worker_id": "zzz-live-02",
            "hostname": "live-host",
            "pid": 9002,
            "status": "RUNNING",
            "heartbeat_at": NOW - timedelta(seconds=5),
            "current_task_count": 1,
            "total_tasks_processed": 11,
            "started_at": NOW - timedelta(days=1),
        },
    ]
    try:
        with engine.begin() as conn:
            conn.execute(sa.insert(worker_registry), dead_rows + live_rows)
        rows = SourceRepo(engine).workers()
        ids = [row["worker_id"] for row in rows]
        assert len(ids) == 1000
        # RUNNING rows sort first, freshest heartbeat before older ones.
        assert ids[:2] == ["zzz-live-02", "zzz-live-01"]
        assert "zzz-live-01" in ids and "zzz-live-02" in ids
    finally:
        engine.dispose()


def test_jobs_nonterminal_and_latest_jobs_prioritize_newest_rows() -> None:
    engine = create_writable_sqlite_engine("sqlite://")
    create_source_schema(engine)
    jobs = [
        {
            "job_id": f"job-{index}",
            "status": "PROCESSING",
            "submission_type": "SINGLE_FILE",
            "source_path": f"/tmp/job-{index}.sql",
            "dialect": "hive",
            "user_id": "u1",
            "product_name": "p1",
            "created_at": NOW - timedelta(hours=3 - index),
            "updated_at": NOW - timedelta(hours=3 - index),
        }
        for index in range(3)
    ]
    try:
        with engine.begin() as conn:
            conn.execute(sa.insert(linting_jobs), jobs)
        source = SourceRepo(engine)
        latest = source.latest_jobs(2)
        assert [row["job_id"] for row in latest] == ["job-2", "job-1"]

        nonterminal = source.jobs_nonterminal(2)
        assert [row["job_id"] for row in nonterminal] == ["job-2", "job-1"]
    finally:
        engine.dispose()


def test_terminal_jobs_pending_completion_prioritizes_newest_jobs() -> None:
    repo = _console_repo()
    created = NOW - timedelta(days=3)
    repo.upsert_jobs_bulk(
        [
            _job_row("job-1", created_at=created, status="COMPLETED"),
            _job_row("job-2", created_at=created + timedelta(hours=1), status="COMPLETED"),
            _job_row("job-3", created_at=created + timedelta(hours=2), status="FAILED"),
        ]
    )
    pending = repo.terminal_jobs_pending_completion(limit=2)
    assert [row["job_id"] for row in pending] == ["job-3", "job-2"]


def test_in_progress_task_ids_only_returns_in_progress_rows() -> None:
    repo = _console_repo()
    repo.upsert_jobs_bulk([_job_row("job-1", created_at=NOW)])
    repo.upsert_tasks_bulk(
        [
            {"task_id": "task-running", "job_id": "job-1", "status": "IN_PROGRESS"},
            {"task_id": "task-done", "job_id": "job-1", "status": "SUCCESS"},
            {"task_id": "task-failed", "job_id": "job-1", "status": "FAILURE"},
        ]
    )
    assert repo.in_progress_task_ids() == ["task-running"]


def test_jobs_table_row_ids_are_unique_for_the_fixture() -> None:
    # Guard the helper above: src_row_id derives from the job suffix.
    rows = [_job_row(f"job-{index}", created_at=NOW) for index in range(3)]
    assert len({row["src_row_id"] for row in rows}) == len(rows)
    assert read_model_jobs.c.job_id is not None
