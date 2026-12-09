"""Deterministic demo service-DB seeder implementing the §7.2 scenario matrix.

Every row is generated from ``random.Random(seed)`` anchored to
``datetime.utcnow()`` at seed time, so repeated runs with the same seed produce
the same identifiers, timestamps and anomalies.

Volumes: 14 days x 60 jobs, ~8 tasks/job and ~33k violations.  The seeder also
writes console-only demo extras: four targets, worker attribution for terminal
tasks and ≥12 audit entries through :class:`~app.services.audit_service.AuditService`.
"""

from __future__ import annotations

import random
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from ..clock import console_iso, source_iso, utc_now
from ..config import Settings
from ..constants import (
    CANCELLED_MARKER,
    JOB_CANCELLED_MARKER,
    SKIP_INVALID_SQL_MARKER,
)
from ..domain.enums import FailureClass
from ..services.audit_service import AuditActor, AuditService
from ..source.engine import create_writable_sqlite_engine
from ..source.schema import (
    create_source_schema,
    drop_source_schema,
    linting_jobs,
    linting_tasks,
    linting_violations,
    rule_definitions,
    worker_registry,
)
from ..store.models import metadata as console_metadata
from ..store.models import users as console_users
from ..store.models import worker_attribution as console_worker_attribution
from ..store.repos.audit import AuditRepo
from ..store.repos.services_hub import ServicesHubRepo
from ..store.repos.targets import TargetsRepo
from . import fixtures

DAYS = 14
JOBS_PER_DAY = 60
TOTAL_JOBS = DAYS * JOBS_PER_DAY
EXPORT_HTML_FILE_LIMIT = 100
APPEAL_RATE = 0.08
NULL_APPEAL_ROWS = 40
ATTRIBUTION_LIMIT = 2000

_RANDOM_FAILURE_CLASSES: tuple[FailureClass, ...] = (
    FailureClass.PERMANENT,
    FailureClass.TIMEOUT,
    FailureClass.INFRA,
    FailureClass.UNKNOWN,
    FailureClass.LEASE_LOST,
)

_UNSET = object()


@dataclass(slots=True)
class SeedSummary:
    seed: int
    anchor: datetime
    jobs: int = 0
    tasks: int = 0
    violations: int = 0
    workers: int = 0
    targets: list[dict[str, Any]] = field(default_factory=list)
    attribution: list[dict[str, Any]] = field(default_factory=list)
    scenario_job_ids: dict[str, list[str]] = field(default_factory=dict)
    audit_entries: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "anchor": source_iso(self.anchor),
            "jobs": self.jobs,
            "tasks": self.tasks,
            "violations": self.violations,
            "workers": self.workers,
            "targets": [target["name"] for target in self.targets],
            "scenario_job_ids": self.scenario_job_ids,
            "audit_entries": self.audit_entries,
        }


def _uuid4(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def _chunks(values: Sequence[Any], size: int = 500) -> Iterable[Sequence[Any]]:
    for index in range(0, len(values), size):
        yield values[index : index + size]


class _SeedBuilder:
    def __init__(self, *, seed: int, anchor: datetime) -> None:
        self.seed = int(seed)
        self.rng = random.Random(self.seed)
        self.anchor = anchor.replace(tzinfo=None)
        self.jobs: list[dict[str, Any]] = []
        self.tasks: list[dict[str, Any]] = []
        self.violations: list[dict[str, Any]] = []
        self.tasks_by_job: dict[str, list[dict[str, Any]]] = {}
        self.scenario: dict[str, list[str]] = {}
        self.rule_hits: dict[str, int] = {}
        self.workers: list[dict[str, Any]] = []
        self._terminal_job_ids: list[str] = []
        self._success_tasks: list[dict[str, Any]] = []
        self._failure_tasks: list[dict[str, Any]] = []

    # --- primitives -------------------------------------------------------
    def _job_id(self) -> str:
        return f"job-{_uuid4(self.rng)}"

    def _task_id(self) -> str:
        return f"task-{_uuid4(self.rng)}"

    def _pick(self, values: Sequence[str]) -> str:
        return values[self.rng.randrange(len(values))]

    def _job(
        self,
        status: str,
        created_at: datetime,
        *,
        updated_at: datetime | None = None,
        error_message: str | None = None,
        rules: Any = _UNSET,
        submission_type: str | None = None,
        dialect: str | None = None,
        product_name: str | None = None,
        user_id: str | None = None,
        boc_batch_number: Any = _UNSET,
        boc_task_number: Any = _UNSET,
        expansion_lease_expires_at: datetime | None = None,
        expansion_started_at: datetime | None = None,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        identifier = job_id or self._job_id()
        if rules is _UNSET:
            rules_value: Any = self._pick_rules()
        else:
            rules_value = rules
        if boc_batch_number is _UNSET:
            batch = self.rng.random() < 0.55
            boc_value = self._pick(fixtures.BOC_BATCHES) if batch else None
        else:
            boc_value = boc_batch_number
        if boc_task_number is _UNSET:
            task_number = (
                f"{self._pick(fixtures.BOC_TASK_PREFIXES)}{self.rng.randint(1000, 9999)}"
                if boc_value
                else None
            )
        else:
            task_number = boc_task_number
        submission = submission_type or (
            "ZIP_ARCHIVE" if self.rng.random() < 0.6 else "SINGLE_FILE"
        )
        source_suffix = ".zip" if submission == "ZIP_ARCHIVE" else ".sql"
        job = {
            "job_id": identifier,
            "status": status,
            "submission_type": submission,
            "source_path": f"jobs/{identifier}/sources/input{source_suffix}",
            "dialect": dialect or self._pick(fixtures.DIALECTS),
            "user_id": user_id or self._pick(fixtures.USERS),
            "product_name": product_name or self._pick(fixtures.PRODUCTS),
            "boc_batch_number": boc_value,
            "boc_task_number": task_number,
            "rules": rules_value,
            "error_message": error_message,
            "expansion_lease_token": None,
            "expansion_lease_expires_at": expansion_lease_expires_at,
            "expansion_started_at": expansion_started_at,
            "created_at": created_at,
            "updated_at": updated_at or created_at,
        }
        self.jobs.append(job)
        self.tasks_by_job[identifier] = []
        if job["status"] in {"COMPLETED", "PARTIALLY_COMPLETED", "FAILED"}:
            self._terminal_job_ids.append(identifier)
        return job

    def _pick_rules(self) -> Any:
        roll = self.rng.random()
        if roll < 0.2:
            return None
        if roll < 0.45:
            return ["ansi"]
        if roll < 0.65:
            return ["all"]
        if roll < 0.85:
            return ["hive"]
        return ["RF02", "L010"]

    def _task(
        self,
        job: Mapping[str, Any],
        status: str,
        *,
        index: int,
        violate: bool = True,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
        updated_at: datetime | None = None,
        error_message: str | None = None,
    ) -> dict[str, Any]:
        job_id = str(job["job_id"])
        task_id = self._task_id()
        job_created = _as_datetime(job["created_at"])
        created = job_created + timedelta(seconds=self.rng.randint(0, 300))
        latest = self.anchor - timedelta(seconds=30)
        if created > latest:
            created = latest - timedelta(seconds=self.rng.randint(60, 900))
        sql_lines = self.rng.randint(20, 300)
        stem = self._pick(("query", "customer", "payment", "settlement", "dim", "fact"))
        source_path = f"jobs/{job_id}/sources/{stem}_{index:03d}.sql"
        counters = {
            "total_violations": None,
            "critical_violations": None,
            "severity_info": None,
            "severity_minor": None,
            "severity_major": None,
            "severity_blocker": None,
            "severity_critical": None,
            "severity_unknown": None,
        }
        worker_id = self._pick(fixtures.ACTIVE_WORKER_IDS)
        token = f"{self.rng.getrandbits(128):032x}"
        claim_id: str | None = None
        lease_token: str | None = None
        claimed_at: datetime | None = None
        lease_expires_at: datetime | None = None
        next_attempt_at: datetime | None = None
        attempt_count = 0
        retry_count = 0
        result_path: str | None = None
        last_error: str | None = None
        terminal = status in {"SUCCESS", "FAILURE"}

        if status == "PENDING":
            updated = updated_at or (created + timedelta(seconds=self.rng.randint(0, 120)))
            if updated > latest:
                updated = latest
        elif status == "IN_PROGRESS":
            started_at = started_at or (
                self.anchor - timedelta(seconds=self.rng.randint(60, 1800))
            )
            created = min(created, started_at - timedelta(seconds=self.rng.randint(5, 300)))
            claimed_at = started_at
            lease_expires_at = self.anchor + timedelta(seconds=self.rng.randint(120, 1800))
            next_attempt_at = started_at
            updated = updated_at or (self.anchor - timedelta(seconds=self.rng.randint(0, 60)))
            claim_id = f"{worker_id}:{token[:8]}"
            lease_token = token
            attempt_count = 1
        else:
            queue_s = self.rng.randint(2, 1800)
            proc_s = self.rng.randint(1, 480)
            started_at = started_at or (created + timedelta(seconds=queue_s))
            finished_at = finished_at or (started_at + timedelta(seconds=proc_s))
            if finished_at > latest:
                finished_at = latest
                started_at = finished_at - timedelta(seconds=proc_s)
            if started_at < created:
                started_at = created
            if finished_at < started_at:
                finished_at = started_at
            updated = updated_at or (
                finished_at
                + timedelta(
                    seconds=self.rng.randint(0, 2),
                    microseconds=self.rng.randint(0, 999_999),
                )
            )
            if updated > latest:
                updated = latest
            if updated < finished_at:
                updated = finished_at
            claimed_at = started_at
            lease_expires_at = finished_at + timedelta(minutes=30)
            next_attempt_at = started_at
            claim_id = f"{worker_id}:{token[:8]}"
            lease_token = token
            attempt_count = self.rng.randint(1, 4) if status == "FAILURE" else 1
            retry_count = max(0, attempt_count - 1)
            if status == "SUCCESS":
                result_path = f"jobs/{job_id}/results/{task_id}.json"
            else:
                message = error_message or self._random_failure_message(job_id)
                error_message = message
                last_error = message

        if status == "SUCCESS" and violate:
            counters = self._add_violations(task_id, job_id, sql_lines, updated)

        task = {
            "task_id": task_id,
            "job_id": job_id,
            "status": status,
            "source_file_path": source_path,
            "result_file_path": result_path,
            "error_message": error_message,
            "sql_lines": sql_lines,
            "total_violations": counters["total_violations"],
            "critical_violations": counters["critical_violations"],
            "severity_info": counters["severity_info"],
            "severity_minor": counters["severity_minor"],
            "severity_major": counters["severity_major"],
            "severity_blocker": counters["severity_blocker"],
            "severity_critical": counters["severity_critical"],
            "severity_unknown": counters["severity_unknown"],
            "priority": self.rng.randint(0, 10),
            "claim_id": claim_id,
            "claimed_at": claimed_at,
            "retry_count": retry_count,
            "lease_token": lease_token,
            "lease_expires_at": lease_expires_at,
            "next_attempt_at": next_attempt_at,
            "attempt_count": attempt_count,
            "started_at": started_at if status != "PENDING" else None,
            "finished_at": finished_at if terminal else None,
            "last_error": last_error,
            "created_at": created,
            "updated_at": updated,
        }
        self.tasks.append(task)
        self.tasks_by_job[job_id].append(task)
        if status == "SUCCESS":
            self._success_tasks.append(task)
        elif status == "FAILURE":
            self._failure_tasks.append(task)
        return task

    def _random_failure_message(self, job_id: str) -> str:
        failure_class = self._pick([cls.value for cls in _RANDOM_FAILURE_CLASSES])
        messages = fixtures.FAILURE_MESSAGES[FailureClass(failure_class)]
        return self._pick(messages).replace("{job_id}", job_id)

    # --- violations -------------------------------------------------------
    def _pick_rule_code(self) -> str:
        if self.rng.random() < 0.18:
            return self._pick(fixtures.UNMAPPED_RULE_CODES)
        return self._pick(fixtures.FIRED_RULE_CODES)

    def _add_violations(
        self, task_id: str, job_id: str, sql_lines: int, created_at: datetime
    ) -> dict[str, Any]:
        roll = self.rng.random()
        if roll < 0.18:
            count = 0
        elif roll < 0.5:
            count = self.rng.randint(1, 5)
        else:
            count = self.rng.randint(5, 20)
        counts = {
            "INFO": 0,
            "MINOR": 0,
            "MAJOR": 0,
            "BLOCKER": 0,
            "CRITICAL": 0,
            "UNKNOWN": 0,
        }
        for _ in range(count):
            code = self._pick_rule_code()
            level = fixtures.RULE_SEVERITY.get(code)
            self.rule_hits[code] = self.rule_hits.get(code, 0) + 1
            counts[str(level) if level is not None else "UNKNOWN"] += 1
            raw_severity = (
                "critical" if level in {"BLOCKER", "CRITICAL", "MAJOR"} else "warning"
            )
            self.violations.append(
                {
                    "task_id": task_id,
                    "job_id": job_id,
                    "rule_code": code,
                    "rule_name": fixtures.RULE_NAME.get(code),
                    "severity": raw_severity,
                    "severity_level": level,
                    "line_no": self.rng.randint(1, max(1, sql_lines)),
                    "line_pos": self.rng.randint(1, 120),
                    "description": self._pick(fixtures.RULE_DESCRIPTIONS[code]),
                    "sql_line": self._pick(fixtures.SQL_LINE_POOL),
                    "fixable": fixtures.RULE_FIXABLE.get(code, False),
                    "is_appealed": self.rng.random() < APPEAL_RATE,
                    "support": None,
                    "created_at": created_at,
                }
            )
        return {
            "total_violations": count,
            "critical_violations": counts["BLOCKER"] + counts["CRITICAL"],
            "severity_info": counts["INFO"],
            "severity_minor": counts["MINOR"],
            "severity_major": counts["MAJOR"],
            "severity_blocker": counts["BLOCKER"],
            "severity_critical": counts["CRITICAL"],
            "severity_unknown": counts["UNKNOWN"],
        }

    # --- build phases -----------------------------------------------------
    def build(self) -> None:
        self._build_base_days()
        self._build_scenarios()
        self._post_process()

    def _build_base_days(self) -> None:
        statuses = (
            ["COMPLETED"] * 33
            + ["PARTIALLY_COMPLETED"] * 8
            + ["FAILED"] * 6
            + ["PROCESSING"] * 6
            + ["EXPANDING"] * 4
            + ["ACCEPTED"] * 3
        )
        for day_offset in range(DAYS):
            day_statuses = list(statuses)
            self.rng.shuffle(day_statuses)
            day_start = (self.anchor - timedelta(days=day_offset)).replace(
                hour=8, minute=0, second=0, microsecond=0
            )
            window_end = min(day_start + timedelta(hours=11), self.anchor - timedelta(minutes=5))
            window_start = day_start
            if window_end <= window_start:
                # The console may boot before 08:00 local; keep day 0 rows in the
                # recent past instead of generating future timestamps.
                window_end = self.anchor - timedelta(minutes=5)
                window_start = window_end - timedelta(minutes=50)
            span_seconds = max(1, int((window_end - window_start).total_seconds()))
            for job_index, status in enumerate(day_statuses):
                created = window_start + timedelta(seconds=self.rng.randint(0, span_seconds))
                job = self._job(status, created)
                global_index = day_offset * JOBS_PER_DAY + job_index
                if global_index == 0:
                    job["rules"] = ["ansi"]
                elif global_index == 1:
                    job["rules"] = ["all"]
                elif global_index == 2:
                    job["rules"] = ["hive"]
                elif global_index == 3:
                    job["rules"] = {"0": "hive"}
                self._populate_day_job(job)

    def _populate_day_job(self, job: dict[str, Any]) -> None:
        status = str(job["status"])
        task_count = self.rng.randint(4, 12)
        if status == "COMPLETED":
            statuses = ["SUCCESS"] * task_count
        elif status == "PARTIALLY_COMPLETED":
            successes = max(1, int(round(task_count * 0.6)))
            statuses = ["SUCCESS"] * successes + ["FAILURE"] * (task_count - successes)
        elif status == "FAILED":
            statuses = ["FAILURE"] * task_count
        elif status == "PROCESSING":
            pool = ["SUCCESS", "IN_PROGRESS", "PENDING", "FAILURE"]
            statuses = [
                "IN_PROGRESS" if index == 0 else "PENDING" if index == 1 else pool[index % 4]
                for index in range(task_count)
            ]
        else:  # ACCEPTED / EXPANDING have no tasks yet
            statuses = []
        for index, task_status in enumerate(statuses):
            self._task(job, task_status, index=index)
        if status == "EXPANDING":
            # A normal in-flight expansion holds a lease; only the dedicated
            # scenario jobs carry NULL/expired leases.
            job["expansion_lease_token"] = f"{self.rng.getrandbits(128):032x}"
            job["expansion_started_at"] = job["created_at"]
            job["expansion_lease_expires_at"] = _as_datetime(
                job["created_at"]
            ) + timedelta(minutes=30)
        self._finalize_job_times(job)

    def _finalize_job_times(self, job: dict[str, Any]) -> None:
        status = str(job["status"])
        tasks = self.tasks_by_job.get(str(job["job_id"]), [])
        if status in {"COMPLETED", "PARTIALLY_COMPLETED", "FAILED"} and tasks:
            job["updated_at"] = max(_as_datetime(task["updated_at"]) for task in tasks)
        elif status == "PROCESSING":
            job["updated_at"] = max(
                _as_datetime(job["created_at"]),
                self.anchor - timedelta(seconds=self.rng.randint(30, 900)),
            )
        elif status == "EXPANDING":
            job["updated_at"] = max(
                _as_datetime(job["created_at"]),
                self.anchor - timedelta(seconds=self.rng.randint(60, 1800)),
            )

    # --- scenario matrix --------------------------------------------------
    def _record(self, label: str, *jobs: Mapping[str, Any]) -> None:
        self.scenario.setdefault(label, []).extend(str(job["job_id"]) for job in jobs)

    def _build_scenarios(self) -> None:
        self._scenario_stuck_expansion()
        self._scenario_unreclaimable()
        self._scenario_finalizing_lag()
        self._scenario_queue()
        self._scenario_cancelled()
        self._scenario_skipped_invalid()
        self._scenario_failure_classes()
        self._scenario_large_export()
        self._build_workers()

    def _scenario_stuck_expansion(self) -> None:
        created = self.anchor - timedelta(minutes=50)
        expired_one = self._job(
            "EXPANDING",
            created,
            updated_at=self.anchor - timedelta(minutes=30),
            expansion_started_at=self.anchor - timedelta(minutes=45),
            expansion_lease_expires_at=self.anchor - timedelta(minutes=10),
        )
        expired_one["expansion_lease_token"] = f"{self.rng.getrandbits(128):032x}"
        expired_two = self._job(
            "EXPANDING",
            created - timedelta(minutes=10),
            updated_at=self.anchor - timedelta(minutes=35),
            expansion_started_at=self.anchor - timedelta(minutes=50),
            expansion_lease_expires_at=self.anchor - timedelta(minutes=5),
        )
        expired_two["expansion_lease_token"] = f"{self.rng.getrandbits(128):032x}"
        null_lease = self._job(
            "EXPANDING",
            self.anchor - timedelta(minutes=35),
            updated_at=self.anchor - timedelta(minutes=20),
            expansion_started_at=self.anchor - timedelta(minutes=30),
        )
        accepted = self._job(
            "ACCEPTED",
            self.anchor - timedelta(minutes=40),
            updated_at=self.anchor - timedelta(minutes=40),
        )
        self._record("stuck_expansion_expired", expired_one, expired_two)
        self._record("stuck_expansion_null", null_lease)
        self._record("accepted_stuck", accepted)

    def _scenario_unreclaimable(self) -> None:
        job = self._job(
            "PROCESSING",
            self.anchor - timedelta(minutes=40),
            updated_at=self.anchor - timedelta(minutes=1),
        )
        tasks = [
            self._task(job, "IN_PROGRESS", index=0),
            self._task(job, "IN_PROGRESS", index=1),
            self._task(job, "IN_PROGRESS", index=2),
        ]
        tasks[0]["lease_expires_at"] = None
        tasks[1]["lease_expires_at"] = None
        self._record("unreclaimable", job)

    def _scenario_finalizing_lag(self) -> None:
        jobs: list[dict[str, Any]] = []
        for index in range(2):
            created = self.anchor - timedelta(minutes=25 + index * 5)
            job = self._job("PROCESSING", created)
            for task_index in range(4):
                task_status = "SUCCESS" if task_index % 2 == 0 else "FAILURE"
                task = self._task(job, task_status, index=task_index)
                task_updated = self.anchor - timedelta(minutes=10 + index)
                task_finished = task_updated - timedelta(seconds=1)
                task_started = _as_datetime(task["started_at"]) or task_finished
                if task_started >= task_finished:
                    task_started = task_finished - timedelta(seconds=30)
                task["started_at"] = task_started
                task["finished_at"] = task_finished
                task["updated_at"] = task_updated
            job["updated_at"] = self.anchor - timedelta(minutes=10 + index)
            jobs.append(job)
        self._record("finalizing_lag", *jobs)

    def _scenario_queue(self) -> None:
        claimable_one = self._job(
            "PROCESSING",
            self.anchor - timedelta(hours=1),
            updated_at=self.anchor - timedelta(minutes=2),
        )
        claimable_two = self._job(
            "PROCESSING",
            self.anchor - timedelta(minutes=50),
            updated_at=self.anchor - timedelta(minutes=3),
        )
        backoff = self._job(
            "PROCESSING",
            self.anchor - timedelta(minutes=45),
            updated_at=self.anchor - timedelta(minutes=2),
        )
        for job, count in ((claimable_one, 30), (claimable_two, 30)):
            for index in range(count):
                task = self._task(job, "PENDING", index=index)
                task["next_attempt_at"] = self.anchor - timedelta(
                    seconds=self.rng.randint(60, 3600)
                )
                task["created_at"] = self.anchor - timedelta(
                    seconds=self.rng.randint(600, 7200)
                )
                task["updated_at"] = task["created_at"] + timedelta(seconds=30)
            for index in range(3):
                self._task(job, "IN_PROGRESS", index=count + index)
        for index in range(30):
            task = self._task(backoff, "PENDING", index=index)
            task["next_attempt_at"] = self.anchor + timedelta(
                seconds=self.rng.randint(300, 1800)
            )
            task["created_at"] = self.anchor - timedelta(
                seconds=self.rng.randint(1200, 7200)
            )
            task["updated_at"] = self.anchor - timedelta(seconds=self.rng.randint(60, 600))
        job_ids = [claimable_one, claimable_two]
        self._record("claimable", *job_ids)
        self._record("backoff", backoff)

    def _scenario_cancelled(self) -> None:
        jobs: list[dict[str, Any]] = []
        for index in range(3):
            status = "FAILED" if index < 2 else "PARTIALLY_COMPLETED"
            created = self.anchor - timedelta(days=index + 1, hours=2)
            job = self._job(
                status,
                created,
                error_message=f"{JOB_CANCELLED_MARKER}，未执行的任务已标记为失败",
            )
            for task_index in range(5):
                task = self._task(job, "FAILURE", index=task_index)
                message = f"{CANCELLED_MARKER}（Job被取消，未执行）"
                task["error_message"] = message
                task["last_error"] = message
            self._task(job, "SUCCESS", index=5)
            self._task(job, "IN_PROGRESS", index=6)
            job["updated_at"] = self.anchor - timedelta(minutes=20 + index * 5)
            jobs.append(job)
        self._record("cancelled", *jobs)

    def _scenario_skipped_invalid(self) -> None:
        job = self._job(
            "FAILED",
            self.anchor - timedelta(days=2, hours=3),
            error_message="部分 SQL 文件无效，已跳过",
        )
        for index in range(12):
            task = self._task(job, "FAILURE", index=index)
            message = (
                f"{SKIP_INVALID_SQL_MARKER}: 文件编码不是 UTF-8 ({index})"
                if index % 2 == 0
                else f"{SKIP_INVALID_SQL_MARKER}: ZIP 内文件损坏 ({index})"
            )
            task["error_message"] = message
            task["last_error"] = message
        job["updated_at"] = self.anchor - timedelta(days=2, hours=2)
        self._record("skipped_invalid", job)

    def _scenario_failure_classes(self) -> None:
        job = self._job(
            "FAILED",
            self.anchor - timedelta(days=3, hours=4),
            error_message="批量任务失败，已进入失败分诊",
        )
        index = 0
        for failure_class in fixtures.FAILURE_CLASS_ORDER:
            if failure_class is FailureClass.SKIPPED_INVALID_SQL:
                continue  # covered by the dedicated 12-task job
            messages = fixtures.FAILURE_MESSAGES[failure_class]
            for offset in range(5):
                task = self._task(job, "FAILURE", index=index)
                message = messages[offset % len(messages)].replace(
                    "{job_id}", str(job["job_id"])
                )
                task["error_message"] = message
                task["last_error"] = message
                index += 1
        job["updated_at"] = self.anchor - timedelta(days=3, hours=3)
        self._record("failure_classes", job)

    def _scenario_large_export(self) -> None:
        job = self._job(
            "COMPLETED",
            self.anchor - timedelta(days=1, hours=5),
            submission_type="ZIP_ARCHIVE",
            error_message=None,
        )
        for index in range(EXPORT_HTML_FILE_LIMIT + 21):
            self._task(job, "SUCCESS", index=index)
        job["updated_at"] = self.anchor - timedelta(days=1, hours=4)
        self._record("large_export", job)

    def _build_workers(self) -> None:
        # Worker rows are materialised in the insert phase from fixtures.
        self.workers = [dict(spec) for spec in fixtures.WORKER_SPECS]

    # --- post-processing --------------------------------------------------
    def _post_process(self) -> None:
        self._ensure_unmapped_rules()
        self._apply_null_appeals()
        self._apply_counter_mismatch()
        self._apply_missing_result_paths()
        self._apply_violation_mismatch()
        self._fix_terminal_job_times()

    def _ensure_unmapped_rules(self) -> None:
        missing = [code for code in fixtures.UNMAPPED_RULE_CODES if code not in self.rule_hits]
        if not missing:
            return
        candidates = [task for task in self._success_tasks if task["total_violations"]]
        if not candidates:
            return
        task = candidates[0]
        for code in missing:
            self.violations.append(
                {
                    "task_id": task["task_id"],
                    "job_id": task["job_id"],
                    "rule_code": code,
                    "rule_name": None,
                    "severity": "warning",
                    "severity_level": None,
                    "line_no": 1,
                    "line_pos": 1,
                    "description": self._pick(fixtures.RULE_DESCRIPTIONS[code]),
                    "sql_line": fixtures.SQL_LINE_POOL[0],
                    "fixable": False,
                    "is_appealed": False,
                    "support": None,
                    "created_at": task["updated_at"],
                }
            )
            task["total_violations"] = int(task["total_violations"] or 0) + 1
            task["severity_unknown"] = int(task["severity_unknown"] or 0) + 1

    def _apply_null_appeals(self) -> None:
        candidates = [
            index
            for index, violation in enumerate(self.violations)
            if violation["is_appealed"] is False
        ]
        if len(candidates) <= NULL_APPEAL_ROWS:
            return
        for index in self.rng.sample(candidates, NULL_APPEAL_ROWS):
            self.violations[index]["is_appealed"] = None

    def _apply_counter_mismatch(self) -> None:
        candidates = [
            task
            for task in self._success_tasks
            if int(task["total_violations"] or 0) > 0
        ]
        for task in candidates[:3]:
            task["total_violations"] = int(task["total_violations"] or 0) + 3
        self.scenario.setdefault("counter_mismatch", []).extend(
            str(task["task_id"]) for task in candidates[:3]
        )

    def _apply_missing_result_paths(self) -> None:
        candidates = [task for task in self._success_tasks if task["result_file_path"]]
        for task in candidates[:2]:
            task["result_file_path"] = None
        self.scenario.setdefault("success_without_result_path", []).extend(
            str(task["task_id"]) for task in candidates[:2]
        )

    def _apply_violation_mismatch(self) -> None:
        jobs_by_id = {str(job["job_id"]): job for job in self.jobs}
        recent_ids = [
            job_id
            for job_id in sorted(
                self._terminal_job_ids,
                key=lambda job_id: _as_datetime(jobs_by_id[job_id]["updated_at"]),
                reverse=True,
            )[:50]
            if job_id in jobs_by_id
        ]
        if len(recent_ids) < 2 or not self.violations:
            return
        recent = set(recent_ids)
        source_violation = next(
            (violation for violation in self.violations if violation["job_id"] in recent),
            None,
        )
        if source_violation is None:
            return
        other_job = next(
            job_id for job_id in recent_ids if job_id != source_violation["job_id"]
        )
        mismatch = dict(source_violation)
        mismatch["job_id"] = other_job
        mismatch["rule_code"] = fixtures.UNMAPPED_RULE_CODES[2]
        mismatch["rule_name"] = None
        mismatch["severity_level"] = None
        self.violations.append(mismatch)
        self.scenario.setdefault("violation_mismatch", []).append(
            str(source_violation["task_id"])
        )

    def _fix_terminal_job_times(self) -> None:
        for job in self.jobs:
            status = job["status"]
            tasks = self.tasks_by_job.get(str(job["job_id"]), [])
            if status in {"COMPLETED", "PARTIALLY_COMPLETED", "FAILED"} and tasks:
                latest = max(_as_datetime(task["updated_at"]) for task in tasks)
                if latest > _as_datetime(job["updated_at"]):
                    job["updated_at"] = latest
            if _as_datetime(job["updated_at"]) < _as_datetime(job["created_at"]):
                job["updated_at"] = job["created_at"]

    # --- output -----------------------------------------------------------
    def summary(self) -> SeedSummary:
        attribution = self._build_attribution()
        return SeedSummary(
            seed=self.seed,
            anchor=self.anchor,
            jobs=len(self.jobs),
            tasks=len(self.tasks),
            violations=len(self.violations),
            workers=len(self.workers),
            targets=[dict(target) for target in fixtures.DEMO_TARGETS],
            attribution=attribution,
            scenario_job_ids=self.scenario,
        )

    def _build_attribution(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for task in self.tasks:
            if len(rows) >= ATTRIBUTION_LIMIT:
                break
            if task["status"] not in {"SUCCESS", "FAILURE"}:
                continue
            claim_id = task["claim_id"]
            if not claim_id:
                continue
            outcome = str(task["status"])
            seen_start = task["claimed_at"] or task["created_at"]
            seen_end = task["finished_at"] or task["updated_at"]
            rows.append(
                {
                    "task_id": task["task_id"],
                    "job_id": task["job_id"],
                    "worker_id": str(claim_id).split(":", 1)[0],
                    "claim_id": str(claim_id),
                    "first_seen_at": console_iso(_as_datetime(seen_start)),
                    "last_seen_at": console_iso(_as_datetime(seen_end)),
                    "outcome": outcome,
                    "outcome_at": console_iso(_as_datetime(seen_end)),
                }
            )
        return rows


def _as_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=None)
    raise TypeError(f"expected datetime, got {type(value).__name__}")


# ---------------------------------------------------------------------------
# Engine + insert helpers
# ---------------------------------------------------------------------------


def _insert_rows(engine: Engine, table: sa.Table, rows: Sequence[Mapping[str, Any]]) -> None:
    if not rows:
        return
    with engine.begin() as conn:
        for chunk in _chunks(rows, 500):
            conn.execute(table.insert(), [dict(row) for row in chunk])


def _rule_rows(anchor: datetime) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    created = anchor - timedelta(days=30)
    for definition in fixtures.RULE_DEFINITIONS:
        row = dict(definition)
        row["created_at"] = created
        row["updated_at"] = created
        row["source"] = row.get("source") or "sqlfluff"
        rows.append(row)
    return rows


def _worker_rows(anchor: datetime) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for spec in fixtures.WORKER_SPECS:
        started_offset = int(spec["started_offset_s"])
        heartbeat_offset = int(spec["heartbeat_offset_s"])
        stopped_offset = spec.get("stopped_offset_s")
        rows.append(
            {
                "worker_id": spec["worker_id"],
                "hostname": spec["hostname"],
                "pid": int(spec["pid"]),
                "status": spec["status"],
                "heartbeat_at": anchor - timedelta(seconds=heartbeat_offset),
                "current_task_count": int(spec["current_task_count"]),
                "total_tasks_processed": int(spec["total_tasks_processed"]),
                "started_at": anchor - timedelta(seconds=started_offset),
                "stopped_at": (
                    anchor - timedelta(seconds=int(stopped_offset))
                    if stopped_offset is not None
                    else None
                ),
            }
        )
    return rows


def reset_service_db(
    url: str,
    *,
    seed: int = 42,
    anchor: datetime | None = None,
) -> SeedSummary:
    """Drop, recreate and seed the demo service database."""
    engine = create_writable_sqlite_engine(url)
    try:
        drop_source_schema(engine)
        create_source_schema(engine)
        return seed_service_db(engine, seed=seed, anchor=anchor, reset=False)
    finally:
        engine.dispose()


def seed_service_db(
    engine: Engine,
    *,
    seed: int = 42,
    anchor: datetime | None = None,
    reset: bool = True,
) -> SeedSummary:
    """Seed the five service tables.  ``reset`` recreates the schema first."""
    if reset:
        drop_source_schema(engine)
        create_source_schema(engine)
    resolved_anchor = (anchor or utc_now()).replace(tzinfo=None)
    builder = _SeedBuilder(seed=seed, anchor=resolved_anchor)
    builder.build()
    summary = builder.summary()

    _insert_rows(engine, rule_definitions, _rule_rows(resolved_anchor))
    _insert_rows(engine, worker_registry, _worker_rows(resolved_anchor))
    _insert_rows(engine, linting_jobs, builder.jobs)
    _insert_rows(engine, linting_tasks, builder.tasks)
    _insert_rows(engine, linting_violations, builder.violations)
    return summary


def service_db_has_rows(engine: Engine) -> bool:
    """True when ``linting_jobs`` exists and contains at least one row."""
    try:
        inspector = sa.inspect(engine)
        if linting_jobs.name not in inspector.get_table_names():
            return False
        with engine.connect() as conn:
            count = conn.execute(
                sa.select(sa.func.count()).select_from(linting_jobs)
            ).scalar_one()
        return int(count) > 0
    except sa.exc.SQLAlchemyError:
        return False


# ---------------------------------------------------------------------------
# Console-only demo extras
# ---------------------------------------------------------------------------


def _ensure_targets(console_engine: Engine) -> list[dict[str, Any]]:
    repo = TargetsRepo(console_engine)
    created: list[dict[str, Any]] = []
    for fixture in fixtures.DEMO_TARGETS:
        existing = repo.get_by_name(str(fixture["name"]))
        if existing is not None:
            created.append(existing)
            continue
        created.append(
            repo.create(
                str(fixture["name"]),
                str(fixture["base_url"]),
                environment=str(fixture.get("environment") or "demo"),
            )
        )
    return created


def _seed_attribution(
    console_engine: Engine, attribution: Sequence[Mapping[str, Any]]
) -> int:
    if not attribution:
        return 0
    written = 0
    with console_engine.begin() as conn:
        statement = sqlite_insert(console_worker_attribution).on_conflict_do_nothing(
            index_elements=["task_id", "claim_id"]
        )
        for chunk in _chunks(list(attribution), 500):
            conn.execute(statement, [dict(row) for row in chunk])
            written += len(chunk)
    return written


def _seed_audit(console_engine: Engine, anchor: datetime) -> int:
    user_repo = sa.select(console_users.c.id, console_users.c.username).where(
        console_users.c.username == "admin"
    )
    with console_engine.connect() as conn:
        admin = conn.execute(user_repo).first()
    actor = AuditActor(
        actor_id=int(admin[0]) if admin is not None else None,
        actor_name=str(admin[1]) if admin is not None else "demo-seeder",
        actor_role="admin",
        auth_mode="local",
        ip="127.0.0.1",
    )
    service = AuditService(AuditRepo(console_engine))
    base_time = anchor - timedelta(minutes=45)
    written = 0
    for index, fixture in enumerate(fixtures.AUDIT_FIXTURES):
        service.write(
            actor=actor,
            action=str(fixture["action"]),
            target_type=str(fixture["target_type"]),
            target_ids=[str(item) for item in fixture.get("target_ids", [])],
            params=dict(fixture.get("params") or {}),
            result=str(fixture["result"]),
            result_detail=fixture.get("result_detail"),
            request_id=f"demo-seed-{index:03d}",
            created_at=console_iso(base_time + timedelta(minutes=index)),
        )
        written += 1
    return written


def ensure_demo_targets(console_engine: Engine) -> list[dict[str, Any]]:
    """Create the four demo targets when missing (idempotent)."""
    return _ensure_targets(console_engine)


# ---------------------------------------------------------------------------
# Demo monitored services (multi-service hub showcase)
# ---------------------------------------------------------------------------
SERVICE_SNAPSHOT_POINTS = 289  # 24 h at a 5-minute cadence
SERVICE_SNAPSHOT_INTERVAL_S = 300

DEMO_SERVICES: tuple[dict[str, Any], ...] = (
    {
        "name": "SQL核验核心服务",
        "plugin_type": "sqlfluff",
        "description": "SQL 核验主服务，负责 Job 展开、任务调度与规则核验。",
        "group_name": "核心平台",
        "poll_interval_s": 3600,
        "config": {
            "base_url": "http://sqlfluff-service:8000",
            "timeout_s": 5.0,
            "tls_verify": False,
        },
    },
    {
        "name": "内部统一配置中心",
        "plugin_type": "http_generic",
        "description": "统一配置下发与灰度开关服务（内部 HTTP 微服务）。",
        "group_name": "基础服务",
        "poll_interval_s": 3600,
        "config": {
            "base_url": "http://config-center:8080",
            "health_path": "/health",
            "method": "GET",
            "expected_status": 200,
            "timeout_s": 3.0,
            "tls_verify": False,
        },
    },
    {
        "name": "业务只读MySQL主库",
        "plugin_type": "mysql_probe",
        "description": "业务只读账号监控主库连接数、慢查询与只读状态。",
        "group_name": "基础服务",
        "poll_interval_s": 3600,
        "config": {
            "host": "mysql.intra",
            "port": 3306,
            "username": "ops_ro",
            "password": "demo-readonly-pass",
            "database": "sqlfluff",
            "timeout_s": 5.0,
        },
    },
)

_SERVICE_STATUS_SUMMARY: dict[str, dict[str, str]] = {
    "sqlfluff": {
        "healthy": "健康检查通过（6/6 项正常）",
        "warning": "Worker 检查告警",
        "unhealthy": "数据库连接失败",
        "unreachable": "健康检查超时",
    },
    "http_generic": {
        "healthy": "健康 · HTTP 200",
        "warning": "响应变慢，延迟偏高",
        "unhealthy": "HTTP 500（期望 200）",
        "unreachable": "服务不可达",
    },
    "mysql_probe": {
        "healthy": "MySQL 8.0.36 · 只读",
        "warning": "部分状态指标不可用",
        "unhealthy": "MySQL 连接失败",
        "unreachable": "MySQL 连接超时",
    },
}


def _demo_status(plugin_type: str, roll: float) -> str:
    if plugin_type == "sqlfluff":
        return (
            "healthy"
            if roll < 0.90
            else "warning"
            if roll < 0.96
            else "unhealthy"
            if roll < 0.99
            else "unreachable"
        )
    if plugin_type == "mysql_probe":
        return (
            "healthy"
            if roll < 0.97
            else "warning"
            if roll < 0.99
            else "unreachable"
        )
    return "healthy" if roll < 0.98 else "warning" if roll < 0.995 else "unreachable"


def _demo_latency(plugin_type: str, rng: random.Random) -> int:
    if plugin_type == "sqlfluff":
        return rng.randint(40, 180)
    if plugin_type == "mysql_probe":
        return rng.randint(2, 20)
    return rng.randint(5, 45)


def _demo_metrics(
    plugin_type: str, rng: random.Random, index: int, status: str
) -> dict[str, Any]:
    if plugin_type == "sqlfluff":
        return {
            "http_status": 503 if status in {"unhealthy", "unreachable"} else 200,
            "checks_total": 6,
            "workers_active": 0 if status == "unreachable" else rng.randint(6, 9),
            "disk_usage_percent": 49.8,
            "cpu_usage_percent": round(rng.uniform(9.0, 32.0), 1),
            "service_version": "1.0.0",
        }
    if plugin_type == "mysql_probe":
        return {
            "server_version": "8.0.36",
            "threads_connected": 0 if status == "unreachable" else rng.randint(8, 20),
            "uptime_s": 30 * 86400 + index * SERVICE_SNAPSHOT_INTERVAL_S,
            "slow_queries": rng.randint(0, 5),
            "questions": 100_000 + index * 47,
            "read_only": 1,
        }
    return {
        "http_status": 500 if status in {"unhealthy", "unreachable"} else 200,
        "body_bytes": 0 if status == "unreachable" else rng.randint(96, 256),
    }


def _demo_probe_rows(
    plugin_type: str, anchor: datetime, seed: int
) -> list[dict[str, Any]]:
    rng = random.Random(seed + {"sqlfluff": 11, "http_generic": 23, "mysql_probe": 37}.get(plugin_type, 41))
    rows: list[dict[str, Any]] = []
    for index in range(SERVICE_SNAPSHOT_POINTS):
        probed_at = anchor - timedelta(
            seconds=(SERVICE_SNAPSHOT_POINTS - 1 - index) * SERVICE_SNAPSHOT_INTERVAL_S
        )
        status = _demo_status(plugin_type, rng.random())
        rows.append(
            {
                "probed_at": console_iso(probed_at),
                "status": status,
                "latency_ms": _demo_latency(plugin_type, rng),
                "summary": _SERVICE_STATUS_SUMMARY[plugin_type][status],
                "metrics": _demo_metrics(plugin_type, rng, index, status),
                "error": (
                    None
                    if status == "healthy"
                    else _SERVICE_STATUS_SUMMARY[plugin_type][status]
                ),
            }
        )
    return rows


def ensure_demo_services(
    console_engine: Engine,
    *,
    anchor: datetime | None = None,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Create the three demo monitored services and 24 h probe history."""
    repo = ServicesHubRepo(console_engine)
    resolved_anchor = (anchor or utc_now()).replace(tzinfo=None)
    rows: list[dict[str, Any]] = []
    for spec in DEMO_SERVICES:
        row = repo.get_by_name(str(spec["name"]))
        if row is None:
            row = repo.create(
                str(spec["name"]),
                str(spec["plugin_type"]),
                dict(spec["config"]),
                description=str(spec["description"]),
                group_name=str(spec["group_name"]),
                enabled=True,
                poll_interval_s=int(spec["poll_interval_s"]),
            )
        service_id = int(row["id"])
        if repo.count_snapshots(service_id) == 0:
            history = _demo_probe_rows(str(spec["plugin_type"]), resolved_anchor, seed)
            repo.bulk_record_snapshots(service_id, history)
            last = history[-1]
            repo.set_last_probe(
                service_id,
                status=str(last["status"]),
                latency_ms=int(last["latency_ms"]),
                summary=str(last["summary"]),
                metrics=last["metrics"],
                error=last["error"],
                probed_at=str(last["probed_at"]),
            )
        refreshed = repo.get(service_id)
        rows.append(refreshed or row)
    return rows


def seed_console_extras(
    console_engine: Engine,
    summary: SeedSummary,
    *,
    anchor: datetime | None = None,
) -> SeedSummary:
    """Seed targets, attribution and audit entries into the console DB."""
    resolved_anchor = (anchor or summary.anchor).replace(tzinfo=None)
    target_rows = _ensure_targets(console_engine)
    _seed_attribution(console_engine, summary.attribution)
    audit_entries = _seed_audit(console_engine, resolved_anchor)
    ensure_demo_services(console_engine, anchor=resolved_anchor, seed=summary.seed)
    summary.targets = target_rows
    summary.audit_entries = audit_entries
    return summary


def seed_demo(
    settings: Settings,
    console_engine: Engine,
    *,
    seed: int | None = None,
    anchor: datetime | None = None,
) -> SeedSummary:
    """Seed the demo service DB from settings, then the console extras."""
    url = settings.resolved_service_database_url
    if not url:
        raise ValueError("demo mode requires a service database URL")
    resolved_seed = settings.demo_seed_value if seed is None else int(seed)
    resolved_anchor = (anchor or utc_now()).replace(tzinfo=None)
    summary = reset_service_db(url, seed=resolved_seed, anchor=resolved_anchor)
    return seed_console_extras(console_engine, summary, anchor=resolved_anchor)


def clear_console_demo_data(console_engine: Engine) -> dict[str, int]:
    """Delete read-model/health/rollup demo rows, keeping users and audit."""
    counts: dict[str, int] = {}
    table_order = [
        "worker_attribution",
        "read_model_job_rules",
        "read_model_tasks",
        "read_model_jobs",
        "health_snapshots",
        "worker_snapshots",
        "sync_state",
        "agg_daily_totals",
        "agg_daily_dim",
        "agg_daily_rules",
        "agg_sla_daily",
        "integrity_runs",
        "service_probe_snapshots",
        "monitored_services",
        "query_history",
        "saved_queries",
    ]
    with console_engine.begin() as conn:
        for table_name in table_order:
            table = console_metadata.tables.get(table_name)
            if table is None:
                continue
            result = conn.execute(sa.delete(table))
            counts[table_name] = int(result.rowcount or 0)
    return counts


__all__ = [
    "APPEAL_RATE",
    "DAYS",
    "DEMO_SERVICES",
    "EXPORT_HTML_FILE_LIMIT",
    "JOBS_PER_DAY",
    "NULL_APPEAL_ROWS",
    "SERVICE_SNAPSHOT_POINTS",
    "SeedSummary",
    "clear_console_demo_data",
    "ensure_demo_services",
    "ensure_demo_targets",
    "reset_service_db",
    "seed_console_extras",
    "seed_demo",
    "seed_service_db",
    "service_db_has_rows",
]
