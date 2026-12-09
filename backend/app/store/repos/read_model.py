"""T1 read-model repository: idempotent upserts plus list/search queries.

Upserts are partial-update safe: only the columns supplied by the poller are
overwritten, and ``first_seen_at`` is never touched after insert.  Every
timestamp stored here is already formatted by the caller (console ISO with
``Z`` or source ISO without) — this layer performs no clock arithmetic (I3).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from ...clock import utc_now_iso
from ..models import (
    read_model_job_rules,
    read_model_jobs,
    read_model_tasks,
    row_to_dict,
    rows_to_dicts,
    worker_attribution,
    worker_snapshots,
)

_JOB_SORTS = {
    "created_at": read_model_jobs.c.src_created_at,
    "updated_at": read_model_jobs.c.src_updated_at,
    "blocking": read_model_jobs.c.blocking_total,
    "violations": read_model_jobs.c.violations_total,
    "tasks": read_model_jobs.c.task_total,
}


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _like(column: sa.ColumnElement[Any], text: str) -> sa.ColumnElement[bool]:
    return column.like(f"%{_escape_like(text)}%", escape="\\")


def _upsert(
    conn: sa.Connection,
    table: sa.Table,
    values: Mapping[str, Any],
    conflict_columns: Sequence[str],
    *,
    preserve: Sequence[str] = (),
) -> None:
    insert_stmt = sqlite_insert(table).values(**dict(values))
    update_columns = {
        key: getattr(insert_stmt.excluded, key)
        for key in values
        if key not in conflict_columns and key not in preserve
    }
    if update_columns:
        statement = insert_stmt.on_conflict_do_update(
            index_elements=list(conflict_columns), set_=update_columns
        )
    else:
        statement = insert_stmt.on_conflict_do_nothing(index_elements=list(conflict_columns))
    conn.execute(statement)


def _normalise_job_values(values: Mapping[str, Any]) -> dict[str, Any]:
    normalised = dict(values)
    if "rules_json" in normalised and not isinstance(normalised["rules_json"], str):
        normalised["rules_json"] = json.dumps(
            normalised["rules_json"], ensure_ascii=False, default=str
        )
    last_synced = normalised.get("last_synced_at") or utc_now_iso()
    normalised["last_synced_at"] = last_synced
    normalised.setdefault("first_seen_at", last_synced)
    return normalised


class ReadModelRepo:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- jobs ------------------------------------------------------------
    def upsert_job(self, values: Mapping[str, Any]) -> None:
        with self.engine.begin() as conn:
            _upsert(
                conn,
                read_model_jobs,
                _normalise_job_values(values),
                ["job_id"],
                preserve=("first_seen_at",),
            )

    def upsert_jobs_bulk(self, rows: Sequence[Mapping[str, Any]]) -> int:
        if not rows:
            return 0
        with self.engine.begin() as conn:
            for row in rows:
                _upsert(
                    conn,
                    read_model_jobs,
                    _normalise_job_values(row),
                    ["job_id"],
                    preserve=("first_seen_at",),
                )
        return len(rows)

    def update_job(self, job_id: str, **fields: Any) -> bool:
        values = {
            key: value for key, value in fields.items() if key not in {"job_id", "first_seen_at"}
        }
        if not values:
            return False
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.update(read_model_jobs)
                .where(read_model_jobs.c.job_id == job_id)
                .values(**values)
            )
        return bool(result.rowcount)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(read_model_jobs).where(read_model_jobs.c.job_id == job_id)
            ).first()
        return row_to_dict(row) if row is not None else None

    def get_jobs_by_ids(self, job_ids: Sequence[str]) -> list[dict[str, Any]]:
        if not job_ids:
            return []
        stmt = sa.select(read_model_jobs).where(read_model_jobs.c.job_id.in_(job_ids))
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def _job_conditions(
        self,
        *,
        statuses: Sequence[str] | None = None,
        submission_type: str | None = None,
        dialect: str | None = None,
        product_name: str | None = None,
        user_id: str | None = None,
        boc_batch_number: str | None = None,
        boc_task_number: str | None = None,
        text: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
        only_problematic: bool = False,
    ) -> list[sa.ColumnElement[bool]]:
        conditions: list[sa.ColumnElement[bool]] = []
        if statuses:
            conditions.append(read_model_jobs.c.status.in_(list(statuses)))
        if submission_type:
            conditions.append(read_model_jobs.c.submission_type == submission_type)
        if dialect:
            conditions.append(read_model_jobs.c.dialect == dialect)
        if product_name:
            conditions.append(read_model_jobs.c.product_name == product_name)
        if user_id:
            conditions.append(read_model_jobs.c.user_id == user_id)
        if boc_batch_number:
            conditions.append(read_model_jobs.c.boc_batch_number == boc_batch_number)
        if boc_task_number:
            conditions.append(read_model_jobs.c.boc_task_number == boc_task_number)
        if text:
            conditions.append(
                sa.or_(
                    _like(read_model_jobs.c.job_id, text),
                    _like(read_model_jobs.c.product_name, text),
                    _like(read_model_jobs.c.user_id, text),
                    _like(read_model_jobs.c.boc_batch_number, text),
                    _like(read_model_jobs.c.boc_task_number, text),
                )
            )
        if created_from is not None:
            conditions.append(read_model_jobs.c.src_created_at >= created_from)
        if created_to is not None:
            conditions.append(read_model_jobs.c.src_created_at <= created_to)
        if only_problematic:
            conditions.append(
                sa.or_(
                    read_model_jobs.c.status.in_(("FAILED", "PARTIALLY_COMPLETED")),
                    read_model_jobs.c.blocking_total > 0,
                    read_model_jobs.c.task_failure > 0,
                )
            )
        return conditions

    def list_jobs(
        self,
        *,
        statuses: Sequence[str] | None = None,
        submission_type: str | None = None,
        dialect: str | None = None,
        product_name: str | None = None,
        user_id: str | None = None,
        boc_batch_number: str | None = None,
        boc_task_number: str | None = None,
        text: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
        only_problematic: bool = False,
        sort: str = "created_at",
        order: str = "desc",
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[dict[str, Any]], int]:
        conditions = self._job_conditions(
            statuses=statuses,
            submission_type=submission_type,
            dialect=dialect,
            product_name=product_name,
            user_id=user_id,
            boc_batch_number=boc_batch_number,
            boc_task_number=boc_task_number,
            text=text,
            created_from=created_from,
            created_to=created_to,
            only_problematic=only_problematic,
        )
        descending = order.lower() != "asc"
        if sort == "failure_rate":
            rate = sa.cast(read_model_jobs.c.task_failure, sa.Float) / sa.func.nullif(
                read_model_jobs.c.task_success + read_model_jobs.c.task_failure, 0
            )
            sort_column: sa.ColumnElement[Any] = rate
            order_clause = (
                sort_column.desc().nulls_last() if descending else sort_column.asc().nulls_last()
            )
        else:
            sort_column = _JOB_SORTS.get(sort, read_model_jobs.c.src_created_at)
            order_clause = sort_column.desc() if descending else sort_column.asc()
        stmt = (
            sa.select(read_model_jobs)
            .where(*conditions)
            .order_by(order_clause, read_model_jobs.c.job_id.asc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        count_stmt = sa.select(sa.func.count()).select_from(read_model_jobs).where(*conditions)
        with self.engine.connect() as conn:
            total = int(conn.execute(count_stmt).scalar_one())
            rows = rows_to_dicts(conn.execute(stmt))
        return rows, total

    def terminal_jobs_pending_completion(self, *, limit: int = 20) -> list[dict[str, Any]]:
        stmt = (
            sa.select(read_model_jobs)
            .where(
                read_model_jobs.c.is_terminal == 1,
                sa.or_(
                    read_model_jobs.c.tasks_synced == 0,
                    read_model_jobs.c.rules_synced == 0,
                ),
            )
            .order_by(read_model_jobs.c.src_created_at.desc(), read_model_jobs.c.job_id.desc())
            .limit(limit)
        )
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def set_job_sync_flags(
        self,
        job_id: str,
        *,
        tasks_synced: int | None = None,
        rules_synced: int | None = None,
        now: str | None = None,
    ) -> bool:
        values: dict[str, Any] = {"last_synced_at": now or utc_now_iso()}
        if tasks_synced is not None:
            values["tasks_synced"] = int(tasks_synced)
        if rules_synced is not None:
            values["rules_synced"] = int(rules_synced)
        return self.update_job(job_id, **values)

    # --- tasks -----------------------------------------------------------
    def upsert_task(self, values: Mapping[str, Any]) -> None:
        normalised = dict(values)
        last_synced = normalised.get("last_synced_at") or utc_now_iso()
        normalised["last_synced_at"] = last_synced
        normalised.setdefault("first_seen_at", last_synced)
        with self.engine.begin() as conn:
            _upsert(
                conn,
                read_model_tasks,
                normalised,
                ["task_id"],
                preserve=("first_seen_at",),
            )

    def upsert_tasks_bulk(self, rows: Sequence[Mapping[str, Any]]) -> int:
        if not rows:
            return 0
        now = utc_now_iso()
        with self.engine.begin() as conn:
            for row in rows:
                normalised = dict(row)
                last_synced = normalised.get("last_synced_at") or now
                normalised["last_synced_at"] = last_synced
                normalised.setdefault("first_seen_at", last_synced)
                _upsert(
                    conn,
                    read_model_tasks,
                    normalised,
                    ["task_id"],
                    preserve=("first_seen_at",),
                )
        return len(rows)

    def update_task(self, task_id: str, **fields: Any) -> bool:
        values = {
            key: value for key, value in fields.items() if key not in {"task_id", "first_seen_at"}
        }
        if not values:
            return False
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.update(read_model_tasks)
                .where(read_model_tasks.c.task_id == task_id)
                .values(**values)
            )
        return bool(result.rowcount)

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(read_model_tasks).where(read_model_tasks.c.task_id == task_id)
            ).first()
        return row_to_dict(row) if row is not None else None

    def in_progress_task_ids(self) -> list[str]:
        """Every task currently marked ``IN_PROGRESS`` in the read model."""
        stmt = sa.select(read_model_tasks.c.task_id).where(
            read_model_tasks.c.status == "IN_PROGRESS"
        )
        with self.engine.connect() as conn:
            return [str(row[0]) for row in conn.execute(stmt)]

    def list_tasks_for_job(
        self,
        job_id: str,
        *,
        statuses: Sequence[str] | None = None,
        failure_class: str | None = None,
        has_violations: bool | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[dict[str, Any]], int]:
        conditions: list[sa.ColumnElement[bool]] = [read_model_tasks.c.job_id == job_id]
        if statuses:
            conditions.append(read_model_tasks.c.status.in_(list(statuses)))
        if failure_class:
            conditions.append(read_model_tasks.c.failure_class == failure_class)
        if has_violations is True:
            conditions.append(sa.func.coalesce(read_model_tasks.c.total_violations, 0) > 0)
        elif has_violations is False:
            conditions.append(sa.func.coalesce(read_model_tasks.c.total_violations, 0) == 0)
        stmt = (
            sa.select(read_model_tasks)
            .where(*conditions)
            .order_by(read_model_tasks.c.src_created_at.asc(), read_model_tasks.c.task_id.asc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        count_stmt = sa.select(sa.func.count()).select_from(read_model_tasks).where(*conditions)
        with self.engine.connect() as conn:
            total = int(conn.execute(count_stmt).scalar_one())
            rows = rows_to_dicts(conn.execute(stmt))
        return rows, total

    # --- failures --------------------------------------------------------
    def _failure_conditions(
        self,
        *,
        failure_classes: Sequence[str] | None = None,
        job_id: str | None = None,
        product_name: str | None = None,
        user_id: str | None = None,
        dialect: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
        retryable_only: bool = False,
    ) -> list[sa.ColumnElement[bool]]:
        conditions: list[sa.ColumnElement[bool]] = []
        if failure_classes:
            values = list(failure_classes)
            if any(value is None for value in values):
                non_null = [value for value in values if value is not None]
                conditions.append(
                    sa.or_(
                        read_model_tasks.c.failure_class.in_(non_null),
                        read_model_tasks.c.failure_class.is_(None),
                    )
                )
            else:
                conditions.append(read_model_tasks.c.failure_class.in_(values))
        if job_id:
            conditions.append(read_model_tasks.c.job_id == job_id)
        if product_name:
            conditions.append(read_model_jobs.c.product_name == product_name)
        if user_id:
            conditions.append(read_model_jobs.c.user_id == user_id)
        if dialect:
            conditions.append(read_model_jobs.c.dialect == dialect)
        if created_from is not None:
            conditions.append(read_model_tasks.c.src_created_at >= created_from)
        if created_to is not None:
            conditions.append(read_model_tasks.c.src_created_at <= created_to)
        if retryable_only:
            conditions.append(read_model_tasks.c.status == "FAILURE")
        return conditions

    def list_failures(
        self,
        *,
        failure_classes: Sequence[str] | None = None,
        job_id: str | None = None,
        product_name: str | None = None,
        user_id: str | None = None,
        dialect: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
        retryable_only: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[dict[str, Any]], int]:
        conditions = self._failure_conditions(
            failure_classes=failure_classes,
            job_id=job_id,
            product_name=product_name,
            user_id=user_id,
            dialect=dialect,
            created_from=created_from,
            created_to=created_to,
            retryable_only=retryable_only,
        )
        join = read_model_tasks.join(
            read_model_jobs, read_model_tasks.c.job_id == read_model_jobs.c.job_id
        )
        stmt = (
            sa.select(
                read_model_tasks,
                read_model_jobs.c.product_name,
                read_model_jobs.c.user_id,
                read_model_jobs.c.dialect,
                read_model_jobs.c.submission_type,
                read_model_jobs.c.boc_batch_number,
                read_model_jobs.c.boc_task_number,
            )
            .select_from(join)
            .where(*conditions)
            .order_by(
                read_model_tasks.c.src_updated_at.desc(),
                read_model_tasks.c.task_id.asc(),
            )
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        count_stmt = sa.select(sa.func.count()).select_from(join).where(*conditions)
        with self.engine.connect() as conn:
            total = int(conn.execute(count_stmt).scalar_one())
            rows = rows_to_dicts(conn.execute(stmt))
        return rows, total

    def failure_class_counts(
        self, *, created_from: str | None = None, created_to: str | None = None
    ) -> list[dict[str, Any]]:
        conditions = self._failure_conditions(created_from=created_from, created_to=created_to)
        stmt = (
            sa.select(
                read_model_tasks.c.failure_class,
                sa.func.count().label("count"),
            )
            .where(*conditions)
            .group_by(read_model_tasks.c.failure_class)
            .order_by(sa.func.count().desc())
        )
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def list_failure_messages(
        self,
        *,
        created_from: str | None = None,
        created_to: str | None = None,
        limit: int = 5000,
    ) -> list[dict[str, Any]]:
        conditions = self._failure_conditions(created_from=created_from, created_to=created_to)
        message = sa.func.coalesce(read_model_tasks.c.error_message, read_model_tasks.c.last_error)
        stmt = (
            sa.select(
                message.label("message"),
                read_model_tasks.c.failure_class,
            )
            .where(*conditions, message.is_not(None))
            .limit(limit)
        )
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    # --- search ----------------------------------------------------------
    def search(self, text: str, *, limit: int = 10) -> dict[str, Any]:
        with self.engine.connect() as conn:
            job_rows = rows_to_dicts(
                conn.execute(
                    sa.select(read_model_jobs)
                    .where(
                        sa.or_(
                            _like(read_model_jobs.c.job_id, text),
                            _like(read_model_jobs.c.product_name, text),
                            _like(read_model_jobs.c.user_id, text),
                            _like(read_model_jobs.c.boc_batch_number, text),
                            _like(read_model_jobs.c.boc_task_number, text),
                        )
                    )
                    .order_by(read_model_jobs.c.src_created_at.desc())
                    .limit(limit)
                )
            )
            task_rows = rows_to_dicts(
                conn.execute(
                    sa.select(
                        read_model_tasks.c.task_id,
                        read_model_tasks.c.job_id,
                        read_model_tasks.c.file_name,
                        read_model_tasks.c.status,
                    )
                    .where(
                        sa.or_(
                            _like(read_model_tasks.c.task_id, text),
                            _like(read_model_tasks.c.file_name, text),
                        )
                    )
                    .order_by(read_model_tasks.c.src_updated_at.desc())
                    .limit(limit)
                )
            )
            product_rows = rows_to_dicts(
                conn.execute(
                    sa.select(
                        read_model_jobs.c.product_name.label("value"),
                        sa.func.count().label("count"),
                    )
                    .where(_like(read_model_jobs.c.product_name, text))
                    .group_by(read_model_jobs.c.product_name)
                    .order_by(sa.func.count().desc(), read_model_jobs.c.product_name.asc())
                    .limit(limit)
                )
            )
        return {"jobs": job_rows, "tasks": task_rows, "products": product_rows}

    # --- worker attribution ---------------------------------------------
    def upsert_attribution(
        self,
        task_id: str,
        job_id: str,
        worker_id: str,
        claim_id: str,
        *,
        seen_at: str | None = None,
    ) -> None:
        timestamp = seen_at or utc_now_iso()
        with self.engine.begin() as conn:
            _upsert(
                conn,
                worker_attribution,
                {
                    "task_id": task_id,
                    "job_id": job_id,
                    "worker_id": worker_id,
                    "claim_id": claim_id,
                    "first_seen_at": timestamp,
                    "last_seen_at": timestamp,
                },
                ["task_id", "claim_id"],
                preserve=("first_seen_at",),
            )

    def list_open_attributions(self, *, limit: int = 1000) -> list[dict[str, Any]]:
        stmt = (
            sa.select(worker_attribution)
            .where(worker_attribution.c.outcome.is_(None))
            .order_by(worker_attribution.c.last_seen_at.asc())
            .limit(limit)
        )
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def close_attribution(
        self, attribution_id: int, outcome: str | None, *, outcome_at: str | None = None
    ) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.update(worker_attribution)
                .where(worker_attribution.c.id == attribution_id)
                .values(outcome=outcome, outcome_at=outcome_at or utc_now_iso())
            )
        return bool(result.rowcount)

    def close_attributions(
        self,
        entries: Sequence[tuple[int, str | None]],
        *,
        outcome_at: str | None = None,
    ) -> int:
        if not entries:
            return 0
        timestamp = outcome_at or utc_now_iso()
        closed = 0
        with self.engine.begin() as conn:
            for attribution_id, outcome in entries:
                result = conn.execute(
                    sa.update(worker_attribution)
                    .where(worker_attribution.c.id == attribution_id)
                    .values(outcome=outcome, outcome_at=timestamp)
                )
                closed += int(result.rowcount or 0)
        return closed

    def worker_throughput(self, *, since: str, until: str | None = None) -> list[dict[str, Any]]:
        conditions: list[sa.ColumnElement[bool]] = [
            worker_attribution.c.outcome.is_not(None),
            worker_attribution.c.outcome_at >= since,
        ]
        if until is not None:
            conditions.append(worker_attribution.c.outcome_at <= until)
        stmt = (
            sa.select(
                worker_attribution.c.worker_id,
                worker_attribution.c.outcome,
                sa.func.count().label("count"),
            )
            .where(*conditions)
            .group_by(worker_attribution.c.worker_id, worker_attribution.c.outcome)
            .order_by(worker_attribution.c.worker_id)
        )
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def worker_attribution_history(
        self, worker_id: str, *, since: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        stmt = sa.select(worker_attribution).where(worker_attribution.c.worker_id == worker_id)
        if since is not None:
            stmt = stmt.where(worker_attribution.c.last_seen_at >= since)
        stmt = stmt.order_by(worker_attribution.c.last_seen_at.desc()).limit(limit)
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    # --- worker snapshots -------------------------------------------------
    def insert_worker_snapshot(
        self,
        worker_id: str,
        *,
        state: str,
        observed_at: str | None = None,
        hostname: str | None = None,
        pid: int | None = None,
        status: str | None = None,
        heartbeat_at: str | None = None,
        current_task_count: int | None = None,
    ) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.insert(worker_snapshots).values(
                    worker_id=worker_id,
                    hostname=hostname,
                    pid=pid,
                    status=status,
                    heartbeat_at=heartbeat_at,
                    current_task_count=current_task_count,
                    state=state,
                    observed_at=observed_at or utc_now_iso(),
                )
            )
            return int(result.inserted_primary_key[0])

    def latest_worker_snapshots(self) -> list[dict[str, Any]]:
        latest_observed = (
            sa.select(
                worker_snapshots.c.worker_id.label("worker_id"),
                sa.func.max(worker_snapshots.c.observed_at).label("max_observed_at"),
            )
            .group_by(worker_snapshots.c.worker_id)
            .subquery()
        )
        # Two writers (the dedicated snapshot loop and the poller) can record
        # the same ``observed_at``; picking MAX(id) within that timestamp keeps
        # exactly one row per worker instead of returning duplicates.
        latest_ids = (
            sa.select(
                worker_snapshots.c.worker_id.label("worker_id"),
                sa.func.max(worker_snapshots.c.id).label("max_id"),
            )
            .join(
                latest_observed,
                sa.and_(
                    worker_snapshots.c.worker_id == latest_observed.c.worker_id,
                    worker_snapshots.c.observed_at
                    == latest_observed.c.max_observed_at,
                ),
            )
            .group_by(worker_snapshots.c.worker_id)
            .subquery()
        )
        stmt = (
            sa.select(worker_snapshots)
            .join(latest_ids, worker_snapshots.c.id == latest_ids.c.max_id)
            .order_by(worker_snapshots.c.worker_id)
        )
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    def worker_snapshot_history(
        self, worker_id: str, *, since: str | None = None, limit: int = 500
    ) -> list[dict[str, Any]]:
        stmt = sa.select(worker_snapshots).where(worker_snapshots.c.worker_id == worker_id)
        if since is not None:
            stmt = stmt.where(worker_snapshots.c.observed_at >= since)
        stmt = stmt.order_by(worker_snapshots.c.observed_at.desc()).limit(limit)
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    # --- per-job rule table ----------------------------------------------
    def replace_job_rules(self, job_id: str, rules: Sequence[Mapping[str, Any]]) -> int:
        rows = [
            {
                "job_id": job_id,
                "rule_code": str(row.get("rule_code") or ""),
                "rule_name": row.get("rule_name"),
                "severity_level": row.get("severity_level"),
                "hits": int(row.get("hits") or 0),
                "files": int(row.get("files") or 0),
                "appealed_hits": int(row.get("appealed_hits") or 0),
                "null_appealed_hits": int(row.get("null_appealed_hits") or 0),
            }
            for row in rules
            if row.get("rule_code")
        ]
        with self.engine.begin() as conn:
            conn.execute(
                sa.delete(read_model_job_rules).where(read_model_job_rules.c.job_id == job_id)
            )
            if rows:
                conn.execute(sa.insert(read_model_job_rules), rows)
        return len(rows)

    def list_job_rules(self, job_id: str) -> list[dict[str, Any]]:
        stmt = (
            sa.select(read_model_job_rules)
            .where(read_model_job_rules.c.job_id == job_id)
            .order_by(read_model_job_rules.c.hits.desc(), read_model_job_rules.c.rule_code)
        )
        with self.engine.connect() as conn:
            return rows_to_dicts(conn.execute(stmt))

    # --- retention --------------------------------------------------------
    def prune_tasks_before(self, *, cutoff: str) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.delete(read_model_tasks).where(read_model_tasks.c.src_created_at < cutoff)
            )
        return int(result.rowcount or 0)

    def prune_terminal_jobs_before(self, *, cutoff: str) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.delete(read_model_jobs).where(
                    read_model_jobs.c.is_terminal == 1,
                    read_model_jobs.c.src_created_at < cutoff,
                )
            )
        return int(result.rowcount or 0)

    def prune_read_model(self, *, tasks_before: str, jobs_before: str) -> tuple[int, int]:
        tasks = self.prune_tasks_before(cutoff=tasks_before)
        jobs = self.prune_terminal_jobs_before(cutoff=jobs_before)
        return tasks, jobs

    def prune_attribution_before(self, *, cutoff: str) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.delete(worker_attribution).where(worker_attribution.c.last_seen_at < cutoff)
            )
        return int(result.rowcount or 0)

    def prune_worker_snapshots_before(self, *, cutoff: str) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                sa.delete(worker_snapshots).where(worker_snapshots.c.observed_at < cutoff)
            )
        return int(result.rowcount or 0)


__all__ = ["ReadModelRepo"]
