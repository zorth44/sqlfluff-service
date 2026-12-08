"""SQLAlchemy Core mirror of the five read-only ``sqlfluff-service`` tables (§5.1).

The service tables are MySQL-native (ENUM, JSON, DATETIME(6), BIGINT).  The
console never migrates or writes them, so this module intentionally uses only
portable generic types:

* ENUM columns are ``String``;
* ``JSON`` stays ``JSON`` (both MySQL 8 and SQLite understand it);
* timestamps are generic ``DateTime`` (naive wall times, no timezone);
* ``linting_violations.id`` is ``BigInteger`` on MySQL and ``Integer`` on
  SQLite so demo autoincrement works.

``create_source_schema`` / ``drop_source_schema`` exist for the demo seeder
only; the production source is never modified (I1/I2, non-goal "no writes").
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.engine import Engine

metadata = sa.MetaData()

# Bigint PK on MySQL, plain INTEGER on SQLite (INTEGER PRIMARY KEY is the only
# SQLite autoincrement rowid alias).
_BigIntPk = sa.BigInteger().with_variant(sa.Integer(), "sqlite")

# ---------------------------------------------------------------------------
# linting_jobs
# ---------------------------------------------------------------------------

linting_jobs = sa.Table(
    "linting_jobs",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("job_id", sa.String(255), nullable=False, unique=True),
    sa.Column("status", sa.String(32), nullable=False),
    sa.Column("submission_type", sa.String(32), nullable=False),
    sa.Column("source_path", sa.String(1024), nullable=False),
    sa.Column("dialect", sa.String(50), nullable=False),
    sa.Column("user_id", sa.String(255), nullable=False),
    sa.Column("product_name", sa.String(255), nullable=False),
    sa.Column("boc_batch_number", sa.String(255), nullable=True),
    sa.Column("boc_task_number", sa.String(255), nullable=True),
    sa.Column("rules", sa.JSON, nullable=True),
    sa.Column("error_message", sa.Text, nullable=True),
    sa.Column("expansion_lease_token", sa.String(64), nullable=True),
    sa.Column("expansion_lease_expires_at", sa.DateTime, nullable=True),
    sa.Column("expansion_started_at", sa.DateTime, nullable=True),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
)

sa.Index("idx_job_status_created", linting_jobs.c.status, linting_jobs.c.created_at)
sa.Index("idx_job_type_status", linting_jobs.c.submission_type, linting_jobs.c.status)
sa.Index("idx_job_user_status", linting_jobs.c.user_id, linting_jobs.c.status)
sa.Index("idx_job_user_created", linting_jobs.c.user_id, linting_jobs.c.created_at)
sa.Index("idx_job_product_status", linting_jobs.c.product_name, linting_jobs.c.status)
sa.Index("idx_job_product_created", linting_jobs.c.product_name, linting_jobs.c.created_at)
sa.Index(
    "idx_job_boc_batch_status", linting_jobs.c.boc_batch_number, linting_jobs.c.status
)
sa.Index(
    "idx_job_boc_batch_created", linting_jobs.c.boc_batch_number, linting_jobs.c.created_at
)
sa.Index("idx_job_boc_task_status", linting_jobs.c.boc_task_number, linting_jobs.c.status)
sa.Index(
    "idx_job_boc_task_created", linting_jobs.c.boc_task_number, linting_jobs.c.created_at
)

# ---------------------------------------------------------------------------
# linting_tasks
# ---------------------------------------------------------------------------

linting_tasks = sa.Table(
    "linting_tasks",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("task_id", sa.String(255), nullable=False, unique=True),
    sa.Column(
        "job_id",
        sa.String(255),
        sa.ForeignKey("linting_jobs.job_id", ondelete="CASCADE"),
        nullable=False,
    ),
    sa.Column("status", sa.String(32), nullable=False),
    sa.Column("source_file_path", sa.String(1024), nullable=False),
    sa.Column("result_file_path", sa.String(1024), nullable=True),
    sa.Column("error_message", sa.Text, nullable=True),
    sa.Column("sql_lines", sa.Integer, nullable=True),
    sa.Column("total_violations", sa.Integer, nullable=True),
    sa.Column("critical_violations", sa.Integer, nullable=True),
    sa.Column("severity_info", sa.Integer, nullable=True),
    sa.Column("severity_minor", sa.Integer, nullable=True),
    sa.Column("severity_major", sa.Integer, nullable=True),
    sa.Column("severity_blocker", sa.Integer, nullable=True),
    sa.Column("severity_critical", sa.Integer, nullable=True),
    sa.Column("severity_unknown", sa.Integer, nullable=True),
    sa.Column("priority", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("claim_id", sa.String(255), nullable=True),
    sa.Column("claimed_at", sa.DateTime, nullable=True),
    sa.Column("retry_count", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("lease_token", sa.String(64), nullable=True),
    sa.Column("lease_expires_at", sa.DateTime, nullable=True),
    sa.Column("next_attempt_at", sa.DateTime, nullable=True),
    sa.Column("attempt_count", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("started_at", sa.DateTime, nullable=True),
    sa.Column("finished_at", sa.DateTime, nullable=True),
    sa.Column("last_error", sa.Text, nullable=True),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
)

sa.Index("idx_task_job_status", linting_tasks.c.job_id, linting_tasks.c.status)
sa.Index("idx_task_status_created", linting_tasks.c.status, linting_tasks.c.created_at)
sa.Index("idx_task_job_created", linting_tasks.c.job_id, linting_tasks.c.created_at)
sa.Index(
    "idx_task_lease_claim",
    linting_tasks.c.status,
    linting_tasks.c.next_attempt_at,
    linting_tasks.c.priority,
    linting_tasks.c.created_at,
    linting_tasks.c.id,
)

# ---------------------------------------------------------------------------
# linting_violations
# ---------------------------------------------------------------------------

linting_violations = sa.Table(
    "linting_violations",
    metadata,
    sa.Column("id", _BigIntPk, primary_key=True, autoincrement=True, nullable=False),
    sa.Column(
        "task_id",
        sa.String(255),
        sa.ForeignKey("linting_tasks.task_id", ondelete="CASCADE"),
        nullable=False,
    ),
    # Denormalized and deliberately NOT a foreign key (service behaviour).
    sa.Column("job_id", sa.String(255), nullable=False),
    sa.Column("rule_code", sa.String(50), nullable=False),
    sa.Column("rule_name", sa.String(200), nullable=True),
    sa.Column("severity", sa.String(20), nullable=True),
    sa.Column("severity_level", sa.String(20), nullable=True),
    sa.Column("line_no", sa.Integer, nullable=True),
    sa.Column("line_pos", sa.Integer, nullable=True),
    sa.Column("description", sa.Text, nullable=True),
    sa.Column("sql_line", sa.Text, nullable=True),
    sa.Column("fixable", sa.Boolean, nullable=True),
    sa.Column("is_appealed", sa.Boolean, nullable=True),
    sa.Column("support", sa.Text, nullable=True),
    sa.Column("created_at", sa.DateTime, nullable=False),
)

sa.Index("ix_linting_violations_task_id", linting_violations.c.task_id)
sa.Index("ix_linting_violations_job_id", linting_violations.c.job_id)

# ---------------------------------------------------------------------------
# rule_definitions
# ---------------------------------------------------------------------------

rule_definitions = sa.Table(
    "rule_definitions",
    metadata,
    sa.Column("rule_code", sa.String(50), primary_key=True, nullable=False),
    sa.Column("rule_name", sa.String(200), nullable=False),
    sa.Column("rule_description", sa.Text, nullable=True),
    sa.Column("applicable_tech_stack", sa.JSON, nullable=False),
    sa.Column("source", sa.String(50), nullable=True),
    sa.Column("verification_method", sa.String(100), nullable=True),
    sa.Column("statement_pattern", sa.String(200), nullable=True),
    sa.Column("severity_level", sa.String(20), nullable=True),
    sa.Column("is_active", sa.Boolean, nullable=False),
    sa.Column("created_at", sa.DateTime, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
)

# ---------------------------------------------------------------------------
# worker_registry
# ---------------------------------------------------------------------------

worker_registry = sa.Table(
    "worker_registry",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("worker_id", sa.String(255), nullable=False, unique=True),
    sa.Column("hostname", sa.String(255), nullable=False),
    sa.Column("pid", sa.Integer, nullable=False),
    sa.Column("status", sa.String(24), nullable=False),
    sa.Column("heartbeat_at", sa.DateTime, nullable=False),
    sa.Column("current_task_count", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column(
        "total_tasks_processed", sa.Integer, nullable=False, server_default=sa.text("0")
    ),
    sa.Column("started_at", sa.DateTime, nullable=False),
    sa.Column("stopped_at", sa.DateTime, nullable=True),
)


def create_source_schema(engine: Engine) -> None:
    """Create the five service tables (demo SQLite only)."""
    metadata.create_all(engine)


def drop_source_schema(engine: Engine) -> None:
    """Drop the five service tables (demo reset only)."""
    metadata.drop_all(engine)


def table_names() -> tuple[str, ...]:
    return tuple(metadata.tables.keys())


__all__ = [
    "create_source_schema",
    "drop_source_schema",
    "linting_jobs",
    "linting_tasks",
    "linting_violations",
    "metadata",
    "rule_definitions",
    "table_names",
    "worker_registry",
]
