"""Regression tests for poller cold start and IN_PROGRESS reconciliation."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from app.config import Settings
from app.services.poller import (
    STATE_BACKFILL_CURSOR_ID,
    STATE_BACKFILL_DONE,
    STATE_JOB_ROW_ID,
    Poller,
)
from app.source.engine import create_writable_sqlite_engine
from app.source.repo import SourceRepo
from app.source.schema import create_source_schema, linting_jobs, linting_tasks
from app.store import Repos, create_console_engine, init_console_store
from app.store.models import read_model_jobs, read_model_tasks

NOW = datetime(2026, 12, 9, 8, 0, 0)


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        demo_mode=False,
        data_dir=tmp_path / "data",
        static_dir=tmp_path / "static",
        poll_interval_seconds=3600,
        worker_snapshot_interval_seconds=3600,
        _env_file=None,
    )


def _poller(tmp_path: Path) -> tuple[Poller, Repos, Any, Any]:
    source_engine = create_writable_sqlite_engine("sqlite://")
    create_source_schema(source_engine)
    console_engine = create_console_engine("sqlite://")
    init_console_store(console_engine)
    repos = Repos.from_engine(console_engine)
    source = SourceRepo(source_engine)
    poller = Poller(_settings(tmp_path), source, repos)
    return poller, repos, source_engine, console_engine


def _job_values(
    row_id: int,
    *,
    status: str = "COMPLETED",
    created_at: datetime | None = None,
) -> dict[str, Any]:
    created = created_at or NOW + timedelta(seconds=row_id)
    return {
        "job_id": f"job-{row_id:04d}",
        "status": status,
        "submission_type": "SINGLE_FILE",
        "source_path": f"/tmp/job-{row_id}.sql",
        "dialect": "hive",
        "user_id": "u1",
        "product_name": "p1",
        "created_at": created,
        "updated_at": created,
    }


def _task_values(
    *,
    task_id: str = "task-1",
    job_id: str = "job-0001",
    status: str = "IN_PROGRESS",
    claim_id: str | None = "worker-1:abc12345",
    lease_expires_at: datetime | None = None,
) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "job_id": job_id,
        "status": status,
        "source_file_path": f"/tmp/{task_id}.sql",
        "claim_id": claim_id,
        "claimed_at": NOW - timedelta(minutes=5),
        "lease_expires_at": (
            lease_expires_at if lease_expires_at is not None else NOW + timedelta(minutes=10)
        ),
        "started_at": NOW - timedelta(minutes=5),
        "created_at": NOW - timedelta(minutes=10),
        "updated_at": NOW,
    }


def test_cold_start_loads_newest_500_and_advances_cursor_to_head(
    tmp_path: Path,
) -> None:
    poller, repos, source_engine, console_engine = _poller(tmp_path)
    try:
        with source_engine.begin() as conn:
            conn.execute(
                sa.insert(linting_jobs),
                [_job_values(index) for index in range(1, 601)],
            )

        first = poller.tick()
        assert first["error"] is None
        assert first["tail"] == 500
        assert int(repos.operations.get_state_json(STATE_JOB_ROW_ID, 0)) == 600
        rows, total = repos.read_model.list_jobs(page_size=100)
        assert total == 500
        with console_engine.connect() as conn:
            min_row_id = conn.execute(
                sa.select(sa.func.min(read_model_jobs.c.src_row_id))
            ).scalar_one()
        # The newest 500 rows (101..600), never the historical tail.
        assert min_row_id == 101
        assert any(row["job_id"] == "job-0600" for row in rows)

        # A second tick tails only brand-new rows from the head.
        with source_engine.begin() as conn:
            conn.execute(
                sa.insert(linting_jobs),
                [_job_values(601, status="PROCESSING")],
            )
        second = poller.tick()
        assert second["error"] is None
        assert second["tail"] == 1
        assert repos.read_model.list_jobs(page_size=100)[1] == 501
        assert repos.read_model.get_job("job-0601") is not None
    finally:
        console_engine.dispose()
        source_engine.dispose()


def test_backfill_stops_at_the_cold_start_head(tmp_path: Path) -> None:
    poller, repos, source_engine, console_engine = _poller(tmp_path)
    try:
        with source_engine.begin() as conn:
            conn.execute(
                sa.insert(linting_jobs),
                [_job_values(index) for index in range(1, 521)],
            )
        poller.tick()
        assert int(repos.operations.get_state_json(STATE_JOB_ROW_ID, 0)) == 520

        stats = poller.run_backfill(force=True, rate_limit=False, max_batches=10)
        assert stats.get("done") is True
        assert stats["jobs"] == 520
        assert int(repos.operations.get_state_json(STATE_BACKFILL_CURSOR_ID, 0)) == 520
        assert int(repos.operations.get_state_json(STATE_BACKFILL_DONE, 0)) == 1
        assert repos.read_model.list_jobs(page_size=100)[1] == 520
    finally:
        console_engine.dispose()
        source_engine.dispose()


def test_poller_reconciles_completed_success_task_out_of_read_model(
    tmp_path: Path,
) -> None:
    poller, repos, source_engine, console_engine = _poller(tmp_path)
    try:
        with source_engine.begin() as conn:
            conn.execute(
                sa.insert(linting_jobs),
                [_job_values(1, status="PROCESSING", created_at=NOW)],
            )
            conn.execute(sa.insert(linting_tasks), [_task_values()])

        first = poller.tick()
        assert first["error"] is None
        assert first["in_progress_synced"] == 1
        running = repos.read_model.get_task("task-1")
        assert running is not None
        assert running["status"] == "IN_PROGRESS"
        assert running["worker_id"] == "worker-1"
        assert repos.read_model.list_open_attributions()

        # The task completes as SUCCESS while its job is still PROCESSING:
        # tasks_non_success will never see it, so reconciliation must.
        with source_engine.begin() as conn:
            conn.execute(
                sa.update(linting_tasks)
                .where(linting_tasks.c.task_id == "task-1")
                .values(
                    status="SUCCESS",
                    claim_id=None,
                    lease_expires_at=None,
                    finished_at=NOW,
                    updated_at=NOW + timedelta(seconds=30),
                )
            )

        second = poller.tick()
        assert second["error"] is None
        assert second["non_success_tasks"] == 0
        completed = repos.read_model.get_task("task-1")
        assert completed is not None
        assert completed["status"] == "SUCCESS"
        assert completed["claim_id"] is None
        assert completed["lease_expires_at"] is None
        assert not repos.read_model.list_open_attributions()
        with console_engine.connect() as conn:
            ghosts = conn.execute(
                sa.select(sa.func.count())
                .select_from(read_model_tasks)
                .where(read_model_tasks.c.status == "IN_PROGRESS")
            ).scalar_one()
        assert int(ghosts) == 0
    finally:
        console_engine.dispose()
        source_engine.dispose()
