"""T1 read-model poller (§5.5).

One tick: tail new jobs by row id → refresh every active job's aggregates →
refresh non-SUCCESS tasks → sync terminal completion (all tasks + per-job rule
summary) → maintain ``worker_attribution`` open/close state → persist
``sync_state``.  Every write is an idempotent upsert.

A separate resumable backfill walks jobs by ``id`` in batches of 200 and is
resumed from ``sync_state``.  Demo bootstrap runs it immediately; production
runs it inside ``OPS_BACKFILL_ACTIVE_HOURS``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa

from ..clock import (
    SourceClock,
    classify_worker_state,
    console_iso,
    parse_ts,
    source_iso,
    utc_now,
    utc_now_iso,
    worker_heartbeat_age_s,
)
from ..config import Settings
from ..constants import (
    IN_PROGRESS_SCAN_LIMIT,
    MAX_IN_LIST,
    SKIP_INVALID_SQL_MARKER,
)
from ..domain.enums import JobStatus, TaskStatus
from ..domain.failure_classifier import classify_failure, job_cancelled
from ..logging import redact
from ..source.budget import SourceError
from ..source.repo import SourceRepo, file_name_from_path, worker_id_from_claim
from ..store.models import read_model_tasks, worker_attribution
from ..store.repos import Repos

logger = logging.getLogger(__name__)

STATE_JOB_ROW_ID = "job_row_id"
STATE_LAST_POLL_AT = "last_poll_at"
STATE_LAST_POLL_MS = "last_poll_ms"
STATE_LAST_POLL_ERROR = "last_poll_error"
STATE_CONSECUTIVE_FAILURES = "consecutive_failures"
STATE_BACKFILL_CURSOR_ID = "backfill_cursor_id"
STATE_BACKFILL_HEAD_ID = "backfill_head_id"
STATE_BACKFILL_STARTED_AT = "backfill_started_at"
STATE_BACKFILL_DONE = "backfill_done"

TICK_BUSY = "tick already running"

TERMINAL_JOB_VALUES: frozenset[str] = frozenset(
    {JobStatus.COMPLETED.value, JobStatus.PARTIALLY_COMPLETED.value, JobStatus.FAILED.value}
)
TERMINAL_TASK_VALUES: frozenset[str] = frozenset(
    {TaskStatus.SUCCESS.value, TaskStatus.FAILURE.value}
)

_AGGREGATE_FIELDS: tuple[str, ...] = (
    "task_total",
    "task_pending",
    "task_in_progress",
    "task_success",
    "task_failure",
    "task_skipped_invalid",
    "task_clean",
    "files_with_violations",
    "sql_lines",
    "violations_total",
    "sev_info",
    "sev_minor",
    "sev_major",
    "sev_blocker",
    "sev_critical",
    "sev_unknown",
)


def _dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    return parse_ts(value)


def _src_iso(value: Any) -> str | None:
    parsed = _dt(value)
    return source_iso(parsed) if parsed is not None else None


def _int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _chunks(values: Sequence[Any], size: int) -> list[Sequence[Any]]:
    return [values[index : index + size] for index in range(0, len(values), size)]


class Poller:
    def __init__(
        self,
        settings: Settings,
        source: SourceRepo | None,
        repos: Repos,
    ) -> None:
        self._settings = settings
        self._source = source
        self._repos = repos
        self._tick_lock = threading.Lock()
        self._backfill_lock = threading.Lock()
        self._last_worker_snapshot = 0.0
        self._source_generation = 0

    # --- source lifecycle -------------------------------------------------
    @property
    def source(self) -> SourceRepo | None:
        return self._source

    @property
    def source_generation(self) -> int:
        return self._source_generation

    def replace_source(
        self,
        source: SourceRepo | None,
        *,
        while_locked: Callable[[], None] | None = None,
    ) -> int:
        """Swap the source while no poll tick is in flight.

        ``while_locked`` runs inside the tick lock, so hot-swap callers can
        clear stale read-model rows before a new tick observes the new source.
        The generation counter makes an in-flight backfill abort at its next
        safe boundary instead of writing rows fetched from the old source.
        """
        with self._tick_lock:
            self._source = source
            self._source_generation += 1
            self._last_worker_snapshot = 0.0
            if while_locked is not None:
                while_locked()
        return self._source_generation

    # --- public API -------------------------------------------------------
    async def run_once(self) -> dict[str, Any]:
        return await asyncio.to_thread(self.tick)

    async def run_initial_sync(self) -> dict[str, Any]:
        return await asyncio.to_thread(self.run_initial_sync_sync)

    def run_initial_sync_sync(self) -> dict[str, Any]:
        backfill = self.run_backfill(force=True, rate_limit=False, max_batches=200)
        tick = self.tick()
        return {"backfill": backfill, "tick": tick}

    async def run_forever(self) -> None:
        while True:
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("poller_loop_error")
            await asyncio.sleep(self._settings.poll_interval_seconds)

    async def run_backfill_forever(self) -> None:
        while True:
            try:
                if not self._backfill_done():
                    await asyncio.to_thread(self.run_backfill)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("backfill_loop_error")
            await asyncio.sleep(60)

    # --- tick -------------------------------------------------------------
    def tick(self) -> dict[str, Any]:
        stats: dict[str, Any] = {
            "tail": 0,
            "active": 0,
            "changed": 0,
            "non_success_tasks": 0,
            "completed_jobs": 0,
            "in_progress_synced": 0,
            "attribution_open": 0,
            "attribution_closed": 0,
            "worker_snapshots": 0,
            "error": None,
        }
        if not self._tick_lock.acquire(blocking=False):
            stats["error"] = TICK_BUSY
            return stats
        started = time.perf_counter()
        try:
            if self._source is None:
                self._record_poll_failure("source database is not configured", 0)
                stats["error"] = "source database is not configured"
                return stats
            clock = self._source.clock()  # fetch/probe the source clock (§1.4)
            now_iso = utc_now_iso()
            cursor = _int(
                self._repos.operations.get_state_json(STATE_JOB_ROW_ID, 0), 0
            )

            # Cold start: hydrate the newest jobs first so the freshest data is
            # visible on tick #1 and later ticks tail new rows in real time.
            # ``run_backfill`` walks older history independently in the
            # background.
            cold_start = cursor <= 0
            tail_rows = (
                self._source.latest_jobs(500)
                if cold_start
                else self._source.jobs_after_row_id(cursor, 500)
            )
            stats["tail"] = len(tail_rows)
            if tail_rows:
                self._repos.read_model.upsert_jobs_bulk(
                    [self._job_stub(row, now_iso) for row in tail_rows]
                )
                cursor = max(_int(row.get("id")) for row in tail_rows)
                if cold_start:
                    self._repos.operations.set_state(
                        STATE_BACKFILL_HEAD_ID, cursor
                    )

            active_rows = self._source.jobs_nonterminal(2000)
            stats["active"] = len(active_rows)
            changed = self._unique_job_ids([*tail_rows, *active_rows])
            stats["changed"] = len(changed)

            for chunk in _chunks(changed, 100):
                aggregates = self._source.task_aggregates(chunk)
                jobs = {str(row["job_id"]): row for row in self._source.jobs_by_ids(chunk)}
                existing = {
                    str(row["job_id"]): row
                    for row in self._repos.read_model.get_jobs_by_ids(chunk)
                }
                values = [
                    self._job_row(
                        jobs[job_id],
                        aggregates.get(job_id, {}),
                        existing.get(job_id),
                        now_iso,
                    )
                    for job_id in chunk
                    if job_id in jobs
                ]
                self._repos.read_model.upsert_jobs_bulk(values)

            for chunk in _chunks(changed, 50):
                task_rows = self._source.tasks_non_success(chunk, 2000)
                if not task_rows:
                    continue
                worker_map = self._attribution_worker_map(
                    [str(row["task_id"]) for row in task_rows]
                )
                self._repos.read_model.upsert_tasks_bulk(
                    [self._task_row(row, worker_map, now_iso) for row in task_rows]
                )
                stats["non_success_tasks"] += len(task_rows)

            stats["completed_jobs"] = self._sync_completion_queue(now_iso)

            in_progress_rows = self._source.in_progress_tasks(
                IN_PROGRESS_SCAN_LIMIT
            )
            stats["in_progress_synced"] = self._reconcile_in_progress(
                in_progress_rows, now_iso
            )
            attribution_stats = self._sync_attribution(
                now_iso, in_progress=in_progress_rows
            )
            stats["attribution_open"] = attribution_stats["open"]
            stats["attribution_closed"] = attribution_stats["closed"]

            stats["worker_snapshots"] = self._snapshot_workers_if_due(clock)

            duration_ms = int((time.perf_counter() - started) * 1000)
            self._repos.operations.set_state_many(
                {
                    STATE_JOB_ROW_ID: cursor,
                    STATE_LAST_POLL_AT: utc_now_iso(),
                    STATE_LAST_POLL_MS: duration_ms,
                    STATE_LAST_POLL_ERROR: None,
                    STATE_CONSECUTIVE_FAILURES: 0,
                }
            )
            self._source.budget.note_poll_success()
            logger.info(
                "poller_tick",
                extra={
                    "duration_ms": duration_ms,
                    "changed": stats["changed"],
                    "completed_jobs": stats["completed_jobs"],
                },
            )
            return stats
        except SourceError as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            message = redact(str(exc))[:500]
            self._record_poll_failure(message, duration_ms)
            stats["error"] = message
            logger.warning("poller_source_error", extra={"error": message})
            return stats
        except Exception as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            message = redact(f"{type(exc).__name__}: {exc}")[:500]
            self._record_poll_failure(message, duration_ms)
            stats["error"] = message
            logger.exception("poller_tick_failed")
            return stats
        finally:
            self._tick_lock.release()

    # --- row builders -----------------------------------------------------
    def _job_stub(self, row: Mapping[str, Any], now_iso: str) -> dict[str, Any]:
        return {
            "job_id": str(row["job_id"]),
            "src_row_id": _int(row.get("id")),
            "status": str(row.get("status") or JobStatus.ACCEPTED.value),
            "submission_type": str(row.get("submission_type") or "SINGLE_FILE"),
            "dialect": str(row.get("dialect") or "ansi"),
            "user_id": str(row.get("user_id") or ""),
            "product_name": str(row.get("product_name") or ""),
            "boc_batch_number": row.get("boc_batch_number"),
            "boc_task_number": row.get("boc_task_number"),
            "source_path": str(row.get("source_path") or ""),
            "rules_json": row.get("rules"),
            "error_message": row.get("error_message"),
            "cancelled": 1 if job_cancelled(row.get("error_message")) else 0,
            "src_created_at": _src_iso(row.get("created_at")) or now_iso,
            "src_updated_at": _src_iso(row.get("updated_at")) or now_iso,
            "expansion_lease_expires_at": _src_iso(
                row.get("expansion_lease_expires_at")
            ),
            "expansion_started_at": _src_iso(row.get("expansion_started_at")),
            "first_seen_at": now_iso,
            "last_synced_at": now_iso,
        }

    def _job_row(
        self,
        job: Mapping[str, Any],
        aggregate: Mapping[str, Any],
        existing: Mapping[str, Any] | None,
        now_iso: str,
    ) -> dict[str, Any]:
        status = str(job.get("status") or JobStatus.ACCEPTED.value)
        is_terminal = status in TERMINAL_JOB_VALUES
        task_pending = _int(aggregate.get("task_pending"))
        task_in_progress = _int(aggregate.get("task_in_progress"))
        sev_blocker = _int(aggregate.get("sev_blocker"))
        sev_critical = _int(aggregate.get("sev_critical"))
        values: dict[str, Any] = {
            "job_id": str(job["job_id"]),
            "src_row_id": _int(job.get("id")),
            "status": status,
            "submission_type": str(job.get("submission_type") or "SINGLE_FILE"),
            "dialect": str(job.get("dialect") or "ansi"),
            "user_id": str(job.get("user_id") or ""),
            "product_name": str(job.get("product_name") or ""),
            "boc_batch_number": job.get("boc_batch_number"),
            "boc_task_number": job.get("boc_task_number"),
            "source_path": str(job.get("source_path") or ""),
            "rules_json": job.get("rules"),
            "error_message": job.get("error_message"),
            "cancelled": 1 if job_cancelled(job.get("error_message")) else 0,
            "failure_class": (
                classify_failure(job.get("error_message"), status=status).value
                if is_terminal
                else None
            ),
            "src_created_at": _src_iso(job.get("created_at")) or now_iso,
            "src_updated_at": _src_iso(job.get("updated_at")) or now_iso,
            "expansion_lease_expires_at": _src_iso(
                job.get("expansion_lease_expires_at")
            ),
            "expansion_started_at": _src_iso(job.get("expansion_started_at")),
            "is_terminal": 1 if is_terminal else 0,
            "finalizing": 1
            if status == JobStatus.PROCESSING.value
            and task_pending + task_in_progress == 0
            else 0,
            "blocking_total": sev_blocker + sev_critical,
            "last_task_updated_at": _src_iso(aggregate.get("last_task_updated_at")),
            "last_synced_at": now_iso,
        }
        for field in _AGGREGATE_FIELDS:
            values[field] = _int(aggregate.get(field))
        existing_terminal = _int((existing or {}).get("is_terminal"))
        if is_terminal and not existing_terminal:
            values["terminal_seen_at"] = now_iso
            values["tasks_synced"] = 0
            values["rules_synced"] = 0
        return values

    def _task_row(
        self,
        row: Mapping[str, Any],
        worker_map: Mapping[str, str],
        now_iso: str,
    ) -> dict[str, Any]:
        task_id = str(row["task_id"])
        status = str(row.get("status") or TaskStatus.PENDING.value)
        error_message = row.get("error_message")
        last_error = row.get("last_error")
        claim_id = row.get("claim_id")
        worker_id = worker_id_from_claim(claim_id) or worker_map.get(task_id)
        return {
            "task_id": task_id,
            "job_id": str(row["job_id"]),
            "status": status,
            "source_file_path": row.get("source_file_path"),
            "file_name": file_name_from_path(row.get("source_file_path")),
            "sql_lines": row.get("sql_lines"),
            "total_violations": row.get("total_violations"),
            "critical_violations_legacy": row.get("critical_violations"),
            "sev_info": row.get("severity_info"),
            "sev_minor": row.get("severity_minor"),
            "sev_major": row.get("severity_major"),
            "sev_blocker": row.get("severity_blocker"),
            "sev_critical": row.get("severity_critical"),
            "sev_unknown": row.get("severity_unknown"),
            "priority": row.get("priority"),
            "attempt_count": row.get("attempt_count"),
            "retry_count": row.get("retry_count"),
            "error_message": error_message,
            "last_error": last_error,
            "failure_class": (
                classify_failure(
                    error_message,
                    last_error,
                    status=status,
                    attempt_count=_int(row.get("attempt_count")),
                ).value
                if status == TaskStatus.FAILURE.value
                else None
            ),
            "is_skipped_invalid": 1
            if SKIP_INVALID_SQL_MARKER in str(error_message or "")
            else 0,
            "result_file_path": row.get("result_file_path"),
            "claim_id": claim_id,
            "worker_id": worker_id,
            "claimed_at": _src_iso(row.get("claimed_at")),
            "started_at": _src_iso(row.get("started_at")),
            "finished_at": _src_iso(row.get("finished_at")),
            "next_attempt_at": _src_iso(row.get("next_attempt_at")),
            "lease_expires_at": _src_iso(row.get("lease_expires_at")),
            "src_created_at": _src_iso(row.get("created_at")),
            "src_updated_at": _src_iso(row.get("updated_at")),
            "last_synced_at": now_iso,
        }

    # --- completion -------------------------------------------------------
    def _sync_completion_queue(self, now_iso: str) -> int:
        completed = 0
        jobs = self._repos.read_model.terminal_jobs_pending_completion(limit=20)
        for job in jobs:
            job_id = str(job["job_id"])
            tasks = self._source.all_tasks_for_job(job_id) if self._source else []
            worker_map = self._attribution_worker_map(
                [str(task["task_id"]) for task in tasks]
            )
            self._repos.read_model.upsert_tasks_bulk(
                [self._task_row(task, worker_map, now_iso) for task in tasks]
            )
            rules = self._source.job_rule_summary(job_id) if self._source else []
            self._repos.read_model.replace_job_rules(job_id, rules)
            totals = self._rule_totals(rules)
            fields: dict[str, Any] = {
                "last_synced_at": now_iso,
                "rules_synced": 1,
                **totals,
            }
            if len(tasks) < 10_000:
                fields["tasks_synced"] = 1
            self._repos.read_model.update_job(job_id, **fields)
            completed += 1
        return completed

    @staticmethod
    def _rule_totals(rules: Sequence[Mapping[str, Any]]) -> dict[str, int]:
        appealed = 0
        appealed_null = 0
        unmapped = 0
        for rule in rules:
            hits = _int(rule.get("hits"))
            appealed += _int(rule.get("appealed_hits"))
            appealed_null += _int(rule.get("null_appealed_hits"))
            if rule.get("severity_level") is None:
                unmapped += hits
        return {
            "appealed_total": appealed,
            "appealed_null": appealed_null,
            "unmapped_total": unmapped,
        }

    # --- attribution / in-progress reconciliation -------------------------
    def _reconcile_in_progress(
        self,
        in_progress: Sequence[Mapping[str, Any]],
        now_iso: str,
    ) -> int:
        """Keep ``read_model_tasks`` in step with live ``IN_PROGRESS`` rows.

        ``tasks_non_success`` never sees a task that completed as ``SUCCESS``,
        so a ghost ``IN_PROGRESS`` row with a long-past ``lease_expires_at``
        would otherwise linger until the whole job turns terminal.  Every live
        in-progress row is upserted, and every read-model row that is no longer
        in the live set is re-fetched by ``task_id`` so its real terminal state
        (and cleared lease/claim) lands immediately.
        """
        if self._source is None:
            return 0
        live_ids = {str(row["task_id"]) for row in in_progress}
        synced = len(in_progress)
        if in_progress:
            self._repos.read_model.upsert_tasks_bulk(
                [self._task_row(row, {}, now_iso) for row in in_progress]
            )
        stale_ids = [
            task_id
            for task_id in self._repos.read_model.in_progress_task_ids()
            if task_id not in live_ids
        ]
        for chunk in _chunks(stale_ids, MAX_IN_LIST):
            rows = self._source.tasks_by_ids(chunk)
            if not rows:
                continue
            worker_map = self._attribution_worker_map(
                [str(row["task_id"]) for row in rows]
            )
            self._repos.read_model.upsert_tasks_bulk(
                [self._task_row(row, worker_map, now_iso) for row in rows]
            )
            synced += len(rows)
        return synced

    def _sync_attribution(
        self,
        now_iso: str,
        *,
        in_progress: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, int]:
        if self._source is None:
            return {"open": 0, "closed": 0}
        if in_progress is None:
            in_progress = self._source.in_progress_tasks(IN_PROGRESS_SCAN_LIMIT)
        present: set[tuple[str, str]] = set()
        worker_map: dict[str, str] = {}
        for row in in_progress:
            claim_id = row.get("claim_id")
            worker_id = worker_id_from_claim(claim_id)
            if not claim_id or not worker_id:
                continue
            task_id = str(row["task_id"])
            self._repos.read_model.upsert_attribution(
                task_id,
                str(row["job_id"]),
                worker_id,
                str(claim_id),
                seen_at=now_iso,
            )
            present.add((task_id, str(claim_id)))
            worker_map[task_id] = worker_id
        open_rows = self._repos.read_model.list_open_attributions(limit=5000)
        stale = [
            row
            for row in open_rows
            if (str(row["task_id"]), str(row["claim_id"])) not in present
        ]
        closed = 0
        if stale:
            statuses = self._task_status_map([str(row["task_id"]) for row in stale])
            entries: list[tuple[int, str | None]] = []
            for row in stale:
                status = statuses.get(str(row["task_id"]))
                outcome = status if status in TERMINAL_TASK_VALUES else "UNKNOWN"
                entries.append((int(row["id"]), outcome))
            closed = self._repos.read_model.close_attributions(
                entries, outcome_at=now_iso
            )
        self._update_task_workers(worker_map)
        return {"open": len(present), "closed": closed}

    def _attribution_worker_map(self, task_ids: Sequence[str]) -> dict[str, str]:
        if not task_ids:
            return {}
        mapping: dict[str, str] = {}
        engine = self._repos.read_model.engine
        with engine.connect() as conn:
            for chunk in _chunks(task_ids, MAX_IN_LIST):
                stmt = (
                    sa.select(
                        worker_attribution.c.task_id,
                        worker_attribution.c.worker_id,
                    )
                    .where(worker_attribution.c.task_id.in_(list(chunk)))
                    .order_by(worker_attribution.c.last_seen_at.asc())
                )
                for row in conn.execute(stmt):
                    mapping[str(row.task_id)] = str(row.worker_id)
        return mapping

    def _task_status_map(self, task_ids: Sequence[str]) -> dict[str, str]:
        if not task_ids:
            return {}
        mapping: dict[str, str] = {}
        engine = self._repos.read_model.engine
        with engine.connect() as conn:
            for chunk in _chunks(task_ids, MAX_IN_LIST):
                stmt = sa.select(
                    read_model_tasks.c.task_id, read_model_tasks.c.status
                ).where(read_model_tasks.c.task_id.in_(list(chunk)))
                for row in conn.execute(stmt):
                    mapping[str(row.task_id)] = str(row.status)
        if self._source is not None:
            # Source status is authoritative when the read model is stale
            # (e.g. a task just completed but its job is not terminal yet).
            with contextlib.suppress(SourceError):
                mapping.update(self._source.task_statuses(task_ids))
        return mapping

    def _update_task_workers(self, worker_map: Mapping[str, str]) -> None:
        if not worker_map:
            return
        engine = self._repos.read_model.engine
        with engine.begin() as conn:
            for task_id, worker_id in worker_map.items():
                conn.execute(
                    sa.update(read_model_tasks)
                    .where(read_model_tasks.c.task_id == task_id)
                    .values(worker_id=worker_id)
                )

    # --- worker snapshots -------------------------------------------------
    def _snapshot_workers_if_due(self, clock: SourceClock | None = None) -> int:
        if self._source is None:
            return 0
        now_monotonic = time.monotonic()
        if now_monotonic - self._last_worker_snapshot < max(
            1, self._settings.worker_snapshot_interval_seconds
        ):
            return 0
        workers = self._source.workers()
        if not workers:
            self._last_worker_snapshot = now_monotonic
            return 0
        console_now = utc_now()
        observed_at = utc_now_iso()
        written = 0
        for worker in workers:
            heartbeat = _dt(worker.get("heartbeat_at"))
            clock_kwargs = {
                "console_now": console_now,
                "db_now": clock.db_now if clock is not None else None,
                "db_utc_now": clock.db_utc_now if clock is not None else None,
            }
            state = classify_worker_state(
                str(worker.get("status") or ""),
                heartbeat,
                stopped=worker.get("stopped_at") is not None,
                **clock_kwargs,
            )
            age = worker_heartbeat_age_s(heartbeat, **clock_kwargs)
            # Store the heartbeat in console-UTC so snapshot readers do not
            # need the source clock to age it.
            console_heartbeat = (
                console_now - timedelta(seconds=max(0, int(age)))
                if age is not None
                else None
            )
            self._repos.read_model.insert_worker_snapshot(
                str(worker["worker_id"]),
                state=state,
                observed_at=observed_at,
                hostname=worker.get("hostname"),
                pid=_int(worker.get("pid")),
                status=worker.get("status"),
                heartbeat_at=(
                    console_iso(console_heartbeat)
                    if console_heartbeat is not None
                    else None
                ),
                current_task_count=_int(worker.get("current_task_count")),
            )
            written += 1
        self._last_worker_snapshot = now_monotonic
        return written

    # --- backfill ---------------------------------------------------------
    def run_backfill(
        self,
        *,
        force: bool = False,
        rate_limit: bool = True,
        max_batches: int = 100,
    ) -> dict[str, Any]:
        stats: dict[str, Any] = {"batches": 0, "jobs": 0, "done": False, "skipped": None}
        if self._source is None:
            stats["skipped"] = "source database is not configured"
            return stats
        if not self._backfill_lock.acquire(blocking=False):
            stats["skipped"] = "backfill already running"
            return stats
        generation = self._source_generation
        source = self._source
        try:
            if not force:
                if self._backfill_done():
                    stats["skipped"] = "already done"
                    stats["done"] = True
                    return stats
                if not self._in_active_window():
                    stats["skipped"] = "outside active hours"
                    return stats
            cursor = _int(
                self._repos.operations.get_state_json(STATE_BACKFILL_CURSOR_ID, 0), 0
            )
            started_at = (
                self._repos.operations.get_state(STATE_BACKFILL_STARTED_AT)
                or utc_now_iso()
            )
            self._repos.operations.set_state(
                STATE_BACKFILL_STARTED_AT, started_at
            )
            while stats["batches"] < max_batches:
                if self._source_changed(generation):
                    stats["skipped"] = "source changed during backfill"
                    return stats
                head = _int(
                    self._repos.operations.get_state_json(
                        STATE_BACKFILL_HEAD_ID, 0
                    ),
                    0,
                )
                if head > 0 and cursor >= head:
                    # The cold-start tick already synced everything at/after
                    # the original head; new rows are tailed in real time.
                    self._repos.operations.set_state(STATE_BACKFILL_DONE, 1)
                    self._repos.operations.set_state(
                        STATE_BACKFILL_CURSOR_ID, cursor
                    )
                    stats["done"] = True
                    break
                rows = source.backfill_jobs_batch(cursor, 200)
                if not rows:
                    self._repos.operations.set_state(STATE_BACKFILL_DONE, 1)
                    self._repos.operations.set_state(
                        STATE_BACKFILL_CURSOR_ID, cursor
                    )
                    stats["done"] = True
                    break
                if self._source_changed(generation):
                    stats["skipped"] = "source changed during backfill"
                    return stats
                ids = [str(row["job_id"]) for row in rows]
                aggregates = source.task_aggregates(ids)
                jobs = {str(row["job_id"]): row for row in rows}
                existing = {
                    str(row["job_id"]): row
                    for row in self._repos.read_model.get_jobs_by_ids(ids)
                }
                now_iso = utc_now_iso()
                if self._source_changed(generation):
                    stats["skipped"] = "source changed during backfill"
                    return stats
                self._repos.read_model.upsert_jobs_bulk(
                    [
                        self._job_row(
                            jobs[job_id], aggregates.get(job_id, {}), existing.get(job_id), now_iso
                        )
                        for job_id in ids
                    ]
                )
                for job_id in ids:
                    if self._source_changed(generation):
                        stats["skipped"] = "source changed during backfill"
                        return stats
                    tasks = source.all_tasks_for_job(job_id)
                    worker_map = self._attribution_worker_map(
                        [str(task["task_id"]) for task in tasks]
                    )
                    self._repos.read_model.upsert_tasks_bulk(
                        [self._task_row(task, worker_map, now_iso) for task in tasks]
                    )
                    rules = source.job_rule_summary(job_id)
                    self._repos.read_model.replace_job_rules(job_id, rules)
                    self._repos.read_model.update_job(
                        job_id,
                        tasks_synced=1,
                        rules_synced=1,
                        last_synced_at=now_iso,
                        **self._rule_totals(rules),
                    )
                cursor = max(_int(row.get("id")) for row in rows)
                stats["batches"] += 1
                stats["jobs"] += len(rows)
                self._repos.operations.set_state_many(
                    {
                        STATE_BACKFILL_CURSOR_ID: cursor,
                        STATE_BACKFILL_STARTED_AT: started_at,
                    }
                )
                if rate_limit and stats["batches"] < max_batches:
                    time.sleep(3)
            return stats
        except SourceError as exc:
            message = redact(str(exc))[:500]
            self._repos.operations.set_state(STATE_LAST_POLL_ERROR, message)
            stats["error"] = message
            return stats
        finally:
            self._backfill_lock.release()

    def _source_changed(self, generation: int) -> bool:
        return generation != self._source_generation

    def _backfill_done(self) -> bool:
        value = self._repos.operations.get_state_json(STATE_BACKFILL_DONE, 0)
        return _int(value) == 1

    def _in_active_window(self) -> bool:
        window = self._settings.backfill_window()
        if window is None:
            return True
        start, end = window
        if start == end:
            return True
        now = utc_now()
        minute = now.hour * 60 + now.minute
        if start < end:
            return start <= minute < end
        return minute >= start or minute < end

    # --- state helpers ----------------------------------------------------
    def _record_poll_failure(self, message: str, duration_ms: int) -> None:
        failures = _int(
            self._repos.operations.get_state_json(STATE_CONSECUTIVE_FAILURES, 0)
        )
        self._repos.operations.set_state_many(
            {
                STATE_LAST_POLL_AT: utc_now_iso(),
                STATE_LAST_POLL_MS: duration_ms,
                STATE_LAST_POLL_ERROR: message,
                STATE_CONSECUTIVE_FAILURES: failures + 1,
            }
        )

    @staticmethod
    def _unique_job_ids(rows: Sequence[Mapping[str, Any]]) -> list[str]:
        seen: set[str] = set()
        ordered: list[str] = []
        for row in rows:
            job_id = str(row.get("job_id") or "")
            if not job_id or job_id in seen:
                continue
            seen.add(job_id)
            ordered.append(job_id)
        return ordered


__all__ = [
    "Poller",
    "STATE_BACKFILL_CURSOR_ID",
    "STATE_BACKFILL_DONE",
    "STATE_BACKFILL_HEAD_ID",
    "STATE_BACKFILL_STARTED_AT",
    "STATE_CONSECUTIVE_FAILURES",
    "STATE_JOB_ROW_ID",
    "STATE_LAST_POLL_AT",
    "STATE_LAST_POLL_ERROR",
    "STATE_LAST_POLL_MS",
    "TICK_BUSY",
]
