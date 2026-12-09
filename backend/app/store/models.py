"""SQLAlchemy Core mirror of ``store/ddl.sql`` (28 tables, exact column names).

``ddl.sql`` is the source of truth; this module is kept byte-for-byte in sync
by the ``test_store_schema_matches_ddl`` contract test.  The console database
stores every timestamp as TEXT: console-generated values end in ``Z`` and
source-copied values are naive wall times without ``Z`` (§3).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import sqlalchemy as sa

metadata = sa.MetaData()

# ---------------------------------------------------------------------------
# Meta / auth
# ---------------------------------------------------------------------------

schema_meta = sa.Table(
    "schema_meta",
    metadata,
    sa.Column("key", sa.Text, primary_key=True),
    sa.Column("value", sa.Text, nullable=False),
)

users = sa.Table(
    "users",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("username", sa.Text, nullable=False, unique=True),
    sa.Column("display_name", sa.Text, nullable=False, server_default=sa.text("''")),
    sa.Column("password_hash", sa.Text, nullable=True),
    sa.Column("role", sa.Text, nullable=False),
    sa.Column("is_active", sa.Integer, nullable=False, server_default=sa.text("1")),
    sa.Column("must_change_password", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("auth_source", sa.Text, nullable=False, server_default=sa.text("'local'")),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("updated_at", sa.Text, nullable=False),
    sa.Column("last_login_at", sa.Text, nullable=True),
    sa.CheckConstraint("role IN ('viewer','operator','admin')"),
    sa.CheckConstraint("auth_source IN ('local','proxy')"),
    sqlite_autoincrement=True,
)

sessions = sa.Table(
    "sessions",
    metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column(
        "user_id",
        sa.Integer,
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    ),
    sa.Column("csrf_token", sa.Text, nullable=False),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("expires_at", sa.Text, nullable=False),
    sa.Column("last_seen_at", sa.Text, nullable=False),
    sa.Column("ip", sa.Text, nullable=True),
    sa.Column("user_agent", sa.Text, nullable=True),
)

login_attempts = sa.Table(
    "login_attempts",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("username", sa.Text, nullable=False),
    sa.Column("ip", sa.Text, nullable=True),
    sa.Column("success", sa.Integer, nullable=False),
    sa.Column("created_at", sa.Text, nullable=False),
    sqlite_autoincrement=True,
)

targets = sa.Table(
    "targets",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("name", sa.Text, nullable=False, unique=True),
    sa.Column("base_url", sa.Text, nullable=False),
    sa.Column("enabled", sa.Integer, nullable=False, server_default=sa.text("1")),
    sa.Column("tls_verify", sa.Integer, nullable=False, server_default=sa.text("1")),
    sa.Column("ca_bundle_path", sa.Text, nullable=True),
    sa.Column("resolved_ip", sa.Text, nullable=True),
    sa.Column("resolved_at", sa.Text, nullable=True),
    sa.Column("service_version", sa.Text, nullable=True),
    sa.Column("environment", sa.Text, nullable=True),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("updated_at", sa.Text, nullable=False),
    sa.Column(
        "created_by",
        sa.Integer,
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    ),
    sqlite_autoincrement=True,
)

datasources = sa.Table(
    "datasources",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("name", sa.Text, nullable=False, unique=True),
    sa.Column("db_type", sa.Text, nullable=False, server_default=sa.text("'mysql'")),
    sa.Column("host", sa.Text, nullable=True),
    sa.Column("port", sa.Integer, nullable=True, server_default=sa.text("3306")),
    sa.Column("username", sa.Text, nullable=True),
    sa.Column("password", sa.Text, nullable=True),
    sa.Column("database_name", sa.Text, nullable=True),
    sa.Column("raw_url", sa.Text, nullable=True),
    sa.Column("is_active", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("last_status", sa.Text, nullable=True),
    sa.Column("last_error", sa.Text, nullable=True),
    sa.Column("last_tested_at", sa.Text, nullable=True),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("updated_at", sa.Text, nullable=False),
    sqlite_autoincrement=True,
)

health_snapshots = sa.Table(
    "health_snapshots",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column(
        "target_id",
        sa.Integer,
        sa.ForeignKey("targets.id", ondelete="CASCADE"),
        nullable=False,
    ),
    sa.Column("checked_at", sa.Text, nullable=False),
    sa.Column("http_status", sa.Integer, nullable=True),
    sa.Column("response_ms", sa.Integer, nullable=True),
    sa.Column("overall_status", sa.Text, nullable=False),
    sa.Column("service_version", sa.Text, nullable=True),
    sa.Column("checks_json", sa.Text, nullable=False),
    sa.Column("error", sa.Text, nullable=True),
    sqlite_autoincrement=True,
)

sync_state = sa.Table(
    "sync_state",
    metadata,
    sa.Column("key", sa.Text, primary_key=True),
    sa.Column("value_json", sa.Text, nullable=False),
    sa.Column("updated_at", sa.Text, nullable=False),
)

# ---------------------------------------------------------------------------
# T1 read model
# ---------------------------------------------------------------------------

read_model_jobs = sa.Table(
    "read_model_jobs",
    metadata,
    sa.Column("job_id", sa.Text, primary_key=True),
    sa.Column("src_row_id", sa.Integer, nullable=False, unique=True),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("submission_type", sa.Text, nullable=False),
    sa.Column("dialect", sa.Text, nullable=False),
    sa.Column("user_id", sa.Text, nullable=False),
    sa.Column("product_name", sa.Text, nullable=False),
    sa.Column("boc_batch_number", sa.Text, nullable=True),
    sa.Column("boc_task_number", sa.Text, nullable=True),
    sa.Column("source_path", sa.Text, nullable=False),
    sa.Column("rules_json", sa.Text, nullable=True),
    sa.Column("error_message", sa.Text, nullable=True),
    sa.Column("cancelled", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("failure_class", sa.Text, nullable=True),
    sa.Column("src_created_at", sa.Text, nullable=False),
    sa.Column("src_updated_at", sa.Text, nullable=False),
    sa.Column("expansion_lease_expires_at", sa.Text, nullable=True),
    sa.Column("expansion_started_at", sa.Text, nullable=True),
    sa.Column("task_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("task_pending", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("task_in_progress", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("task_success", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("task_failure", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("task_skipped_invalid", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("task_clean", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("files_with_violations", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sql_lines", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("violations_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_info", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_minor", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_major", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_blocker", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_critical", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_unknown", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("blocking_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("appealed_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("appealed_null", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("unmapped_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("last_task_updated_at", sa.Text, nullable=True),
    sa.Column("is_terminal", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("finalizing", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("terminal_seen_at", sa.Text, nullable=True),
    sa.Column("tasks_synced", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("rules_synced", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("first_seen_at", sa.Text, nullable=False),
    sa.Column("last_synced_at", sa.Text, nullable=False),
)

read_model_tasks = sa.Table(
    "read_model_tasks",
    metadata,
    sa.Column("task_id", sa.Text, primary_key=True),
    sa.Column(
        "job_id",
        sa.Text,
        sa.ForeignKey("read_model_jobs.job_id", ondelete="CASCADE"),
        nullable=False,
    ),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("source_file_path", sa.Text, nullable=True),
    sa.Column("file_name", sa.Text, nullable=True),
    sa.Column("sql_lines", sa.Integer, nullable=True),
    sa.Column("total_violations", sa.Integer, nullable=True),
    sa.Column("critical_violations_legacy", sa.Integer, nullable=True),
    sa.Column("sev_info", sa.Integer, nullable=True),
    sa.Column("sev_minor", sa.Integer, nullable=True),
    sa.Column("sev_major", sa.Integer, nullable=True),
    sa.Column("sev_blocker", sa.Integer, nullable=True),
    sa.Column("sev_critical", sa.Integer, nullable=True),
    sa.Column("sev_unknown", sa.Integer, nullable=True),
    sa.Column("priority", sa.Integer, nullable=True),
    sa.Column("attempt_count", sa.Integer, nullable=True),
    sa.Column("retry_count", sa.Integer, nullable=True),
    sa.Column("error_message", sa.Text, nullable=True),
    sa.Column("last_error", sa.Text, nullable=True),
    sa.Column("failure_class", sa.Text, nullable=True),
    sa.Column("is_skipped_invalid", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("result_file_path", sa.Text, nullable=True),
    sa.Column("claim_id", sa.Text, nullable=True),
    sa.Column("worker_id", sa.Text, nullable=True),
    sa.Column("claimed_at", sa.Text, nullable=True),
    sa.Column("started_at", sa.Text, nullable=True),
    sa.Column("finished_at", sa.Text, nullable=True),
    sa.Column("next_attempt_at", sa.Text, nullable=True),
    sa.Column("lease_expires_at", sa.Text, nullable=True),
    sa.Column("src_created_at", sa.Text, nullable=True),
    sa.Column("src_updated_at", sa.Text, nullable=True),
    sa.Column("first_seen_at", sa.Text, nullable=False),
    sa.Column("last_synced_at", sa.Text, nullable=False),
)

read_model_job_rules = sa.Table(
    "read_model_job_rules",
    metadata,
    sa.Column(
        "job_id",
        sa.Text,
        sa.ForeignKey("read_model_jobs.job_id", ondelete="CASCADE"),
        nullable=False,
    ),
    sa.Column("rule_code", sa.Text, nullable=False),
    sa.Column("rule_name", sa.Text, nullable=True),
    sa.Column("severity_level", sa.Text, nullable=True),
    sa.Column("hits", sa.Integer, nullable=False),
    sa.Column("files", sa.Integer, nullable=False),
    sa.Column("appealed_hits", sa.Integer, nullable=False),
    sa.Column("null_appealed_hits", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.PrimaryKeyConstraint("job_id", "rule_code"),
)

worker_attribution = sa.Table(
    "worker_attribution",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("task_id", sa.Text, nullable=False),
    sa.Column("job_id", sa.Text, nullable=False),
    sa.Column("worker_id", sa.Text, nullable=False),
    sa.Column("claim_id", sa.Text, nullable=False),
    sa.Column("first_seen_at", sa.Text, nullable=False),
    sa.Column("last_seen_at", sa.Text, nullable=False),
    sa.Column("outcome", sa.Text, nullable=True),
    sa.Column("outcome_at", sa.Text, nullable=True),
    sa.UniqueConstraint("task_id", "claim_id"),
    sqlite_autoincrement=True,
)

worker_snapshots = sa.Table(
    "worker_snapshots",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("worker_id", sa.Text, nullable=False),
    sa.Column("hostname", sa.Text, nullable=True),
    sa.Column("pid", sa.Integer, nullable=True),
    sa.Column("status", sa.Text, nullable=True),
    sa.Column("heartbeat_at", sa.Text, nullable=True),
    sa.Column("current_task_count", sa.Integer, nullable=True),
    sa.Column("state", sa.Text, nullable=False),
    sa.Column("observed_at", sa.Text, nullable=False),
    sqlite_autoincrement=True,
)

# ---------------------------------------------------------------------------
# T2 rollups
# ---------------------------------------------------------------------------

agg_daily_totals = sa.Table(
    "agg_daily_totals",
    metadata,
    sa.Column("day", sa.Text, primary_key=True),
    sa.Column("jobs_created", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("jobs_completed", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("jobs_partial", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("jobs_failed", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("tasks_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("tasks_success", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("tasks_failure", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("tasks_skipped_invalid", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sql_lines", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("violations_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_info", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_minor", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_major", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_blocker", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_critical", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("sev_unknown", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("blocking_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("appealed_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("unmapped_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("clean_files", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("computed_at", sa.Text, nullable=False),
)

agg_daily_dim = sa.Table(
    "agg_daily_dim",
    metadata,
    sa.Column("day", sa.Text, nullable=False),
    sa.Column("dim_type", sa.Text, nullable=False),
    sa.Column("dim_value", sa.Text, nullable=False),
    sa.Column("jobs_created", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("jobs_completed", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("jobs_partial", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("jobs_failed", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("tasks_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("tasks_success", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("tasks_failure", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("tasks_skipped_invalid", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("violations_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("blocking_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("appealed_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("unmapped_total", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("clean_files", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("computed_at", sa.Text, nullable=False),
    sa.PrimaryKeyConstraint("day", "dim_type", "dim_value"),
    sa.CheckConstraint("dim_type IN ('product','user','dialect','submission_type')"),
)

agg_daily_rules = sa.Table(
    "agg_daily_rules",
    metadata,
    sa.Column("day", sa.Text, nullable=False),
    sa.Column("rule_code", sa.Text, nullable=False),
    sa.Column("severity_level", sa.Text, nullable=True),
    sa.Column("hits", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("files", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("appealed_hits", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("unmapped_hits", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("computed_at", sa.Text, nullable=False),
    sa.PrimaryKeyConstraint("day", "rule_code", "severity_level"),
)

agg_sla_daily = sa.Table(
    "agg_sla_daily",
    metadata,
    sa.Column("day", sa.Text, nullable=False),
    sa.Column("group_type", sa.Text, nullable=False),
    sa.Column("group_value", sa.Text, nullable=False),
    sa.Column("n_tasks", sa.Integer, nullable=False),
    sa.Column("queue_p50_ms", sa.Integer, nullable=True),
    sa.Column("queue_p95_ms", sa.Integer, nullable=True),
    sa.Column("proc_p50_ms", sa.Integer, nullable=True),
    sa.Column("proc_p95_ms", sa.Integer, nullable=True),
    sa.Column("over_30m", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("computed_at", sa.Text, nullable=False),
    sa.PrimaryKeyConstraint("day", "group_type", "group_value"),
    sa.CheckConstraint("group_type IN ('overall','dialect','product')"),
)

# ---------------------------------------------------------------------------
# Ops state
# ---------------------------------------------------------------------------

saved_views = sa.Table(
    "saved_views",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column(
        "owner_id",
        sa.Integer,
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    ),
    sa.Column("module", sa.Text, nullable=False),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("query_json", sa.Text, nullable=False),
    sa.Column("is_shared", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("updated_at", sa.Text, nullable=False),
    sa.UniqueConstraint("owner_id", "module", "name"),
    sqlite_autoincrement=True,
)

alert_thresholds = sa.Table(
    "alert_thresholds",
    metadata,
    sa.Column("key", sa.Text, primary_key=True),
    sa.Column("value_json", sa.Text, nullable=False),
    sa.Column(
        "updated_by",
        sa.Integer,
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    ),
    sa.Column("updated_at", sa.Text, nullable=False),
)

mutation_operations = sa.Table(
    "mutation_operations",
    metadata,
    sa.Column("operation_id", sa.Text, primary_key=True),
    sa.Column(
        "user_id",
        sa.Integer,
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    ),
    sa.Column("action", sa.Text, nullable=False),
    sa.Column("request_json", sa.Text, nullable=False),
    sa.Column("response_json", sa.Text, nullable=True),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("completed_at", sa.Text, nullable=True),
    sa.CheckConstraint("status IN ('in_flight','done','failed')"),
)

audit_log = sa.Table(
    "audit_log",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column(
        "actor_id",
        sa.Integer,
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    ),
    sa.Column("actor_name", sa.Text, nullable=False),
    sa.Column("actor_role", sa.Text, nullable=False),
    sa.Column("auth_mode", sa.Text, nullable=False),
    sa.Column("action", sa.Text, nullable=False),
    sa.Column("target_type", sa.Text, nullable=False),
    sa.Column("target_ids_json", sa.Text, nullable=False),
    sa.Column("params_json", sa.Text, nullable=False),
    sa.Column("before_state_json", sa.Text, nullable=True),
    sa.Column("result", sa.Text, nullable=False),
    sa.Column("result_detail_json", sa.Text, nullable=True),
    sa.Column("service_request_id", sa.Text, nullable=True),
    sa.Column("duration_ms", sa.Integer, nullable=True),
    sa.Column("request_id", sa.Text, nullable=False),
    sa.Column("ip", sa.Text, nullable=True),
    sa.Column("prev_hash", sa.Text, nullable=False),
    sa.Column("entry_hash", sa.Text, nullable=False),
    sa.CheckConstraint("result IN ('success','partial','failure','blocked','error')"),
    sqlite_autoincrement=True,
)

slow_query_log = sa.Table(
    "slow_query_log",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("tier", sa.Text, nullable=False),
    sa.Column("statement_name", sa.Text, nullable=False),
    sa.Column("duration_ms", sa.Integer, nullable=False),
    sa.Column("row_count", sa.Integer, nullable=True),
    sa.Column("endpoint", sa.Text, nullable=True),
    sa.Column("request_id", sa.Text, nullable=True),
    sqlite_autoincrement=True,
)

upstream_call_log = sa.Table(
    "upstream_call_log",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("target_id", sa.Integer, nullable=True),
    sa.Column("method", sa.Text, nullable=False),
    sa.Column("path", sa.Text, nullable=False),
    sa.Column("http_status", sa.Integer, nullable=True),
    sa.Column("duration_ms", sa.Integer, nullable=True),
    sa.Column("service_request_id", sa.Text, nullable=True),
    sa.Column("request_id", sa.Text, nullable=True),
    sa.Column("error", sa.Text, nullable=True),
    sqlite_autoincrement=True,
)

integrity_runs = sa.Table(
    "integrity_runs",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("started_at", sa.Text, nullable=False),
    sa.Column("finished_at", sa.Text, nullable=True),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("results_json", sa.Text, nullable=True),
    sa.Column(
        "triggered_by",
        sa.Integer,
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    ),
    sa.CheckConstraint("status IN ('running','done','failed')"),
    sqlite_autoincrement=True,
)

# ---------------------------------------------------------------------------
# Explorer / read-only SQL console
# ---------------------------------------------------------------------------

saved_queries = sa.Table(
    "saved_queries",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("name", sa.Text, nullable=False, unique=True),
    sa.Column("description", sa.Text, nullable=False, server_default=sa.text("''")),
    sa.Column("sql_text", sa.Text, nullable=False),
    sa.Column("category", sa.Text, nullable=False, server_default=sa.text("'自定义'")),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("updated_at", sa.Text, nullable=False),
    sqlite_autoincrement=True,
)

query_history = sa.Table(
    "query_history",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("sql_text", sa.Text, nullable=False),
    sa.Column("dialect", sa.Text, nullable=True),
    sa.Column("row_count", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("duration_ms", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("error", sa.Text, nullable=True),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.CheckConstraint("status IN ('success','error','blocked')"),
    sqlite_autoincrement=True,
)

# ---------------------------------------------------------------------------
# Multi-service monitoring hub
# ---------------------------------------------------------------------------

monitored_services = sa.Table(
    "monitored_services",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("name", sa.Text, nullable=False, unique=True),
    sa.Column("plugin_type", sa.Text, nullable=False),
    sa.Column("description", sa.Text, nullable=False, server_default=sa.text("''")),
    sa.Column(
        "group_name", sa.Text, nullable=False, server_default=sa.text("'默认分组'")
    ),
    sa.Column("config_json", sa.Text, nullable=False),
    sa.Column("enabled", sa.Integer, nullable=False, server_default=sa.text("1")),
    sa.Column(
        "poll_interval_s", sa.Integer, nullable=False, server_default=sa.text("60")
    ),
    sa.Column("last_status", sa.Text, nullable=True),
    sa.Column("last_latency_ms", sa.Integer, nullable=True),
    sa.Column("last_summary", sa.Text, nullable=True),
    sa.Column("last_metrics_json", sa.Text, nullable=True),
    sa.Column("last_error", sa.Text, nullable=True),
    sa.Column("last_probed_at", sa.Text, nullable=True),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("updated_at", sa.Text, nullable=False),
    sqlite_autoincrement=True,
)

service_probe_snapshots = sa.Table(
    "service_probe_snapshots",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column(
        "service_id",
        sa.Integer,
        sa.ForeignKey("monitored_services.id", ondelete="CASCADE"),
        nullable=False,
    ),
    sa.Column("probed_at", sa.Text, nullable=False),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("latency_ms", sa.Integer, nullable=True),
    sa.Column("summary", sa.Text, nullable=True),
    sa.Column("metrics_json", sa.Text, nullable=True),
    sa.Column("error", sa.Text, nullable=True),
    sqlite_autoincrement=True,
)

# ---------------------------------------------------------------------------
# Indexes (names are referenced verbatim in integrity note strings)
# ---------------------------------------------------------------------------

sa.Index("idx_sessions_user", sessions.c.user_id)
sa.Index("idx_sessions_expires", sessions.c.expires_at)
sa.Index(
    "idx_login_lookup", login_attempts.c.username, login_attempts.c.ip, login_attempts.c.created_at
)
sa.Index("idx_datasources_active", datasources.c.is_active)
sa.Index(
    "idx_health_target_time", health_snapshots.c.target_id, health_snapshots.c.checked_at.desc()
)

sa.Index("idx_rm_jobs_created", read_model_jobs.c.src_created_at.desc())
sa.Index(
    "idx_rm_jobs_status_created",
    read_model_jobs.c.status,
    read_model_jobs.c.src_created_at.desc(),
)
sa.Index(
    "idx_rm_jobs_dialect",
    read_model_jobs.c.dialect,
    read_model_jobs.c.src_created_at.desc(),
)
sa.Index(
    "idx_rm_jobs_product",
    read_model_jobs.c.product_name,
    read_model_jobs.c.src_created_at.desc(),
)
sa.Index(
    "idx_rm_jobs_user",
    read_model_jobs.c.user_id,
    read_model_jobs.c.src_created_at.desc(),
)
sa.Index(
    "idx_rm_jobs_boc_batch",
    read_model_jobs.c.boc_batch_number,
    read_model_jobs.c.src_created_at.desc(),
)
sa.Index(
    "idx_rm_jobs_terminal",
    read_model_jobs.c.is_terminal,
    read_model_jobs.c.src_created_at.desc(),
)
sa.Index(
    "idx_rm_jobs_failure",
    read_model_jobs.c.failure_class,
    read_model_jobs.c.src_created_at.desc(),
)

sa.Index("idx_rm_tasks_job", read_model_tasks.c.job_id)
sa.Index("idx_rm_tasks_status_upd", read_model_tasks.c.status, read_model_tasks.c.src_updated_at)
sa.Index(
    "idx_rm_tasks_failure",
    read_model_tasks.c.failure_class,
    read_model_tasks.c.src_created_at.desc(),
)
sa.Index(
    "idx_rm_tasks_worker",
    read_model_tasks.c.worker_id,
    read_model_tasks.c.finished_at.desc(),
)
sa.Index("idx_rm_tasks_lease", read_model_tasks.c.lease_expires_at)

sa.Index("idx_rm_rules_rule", read_model_job_rules.c.rule_code, read_model_job_rules.c.job_id)
sa.Index(
    "idx_attr_worker",
    worker_attribution.c.worker_id,
    worker_attribution.c.last_seen_at.desc(),
)
sa.Index("idx_attr_task", worker_attribution.c.task_id)
sa.Index(
    "idx_worker_snap",
    worker_snapshots.c.worker_id,
    worker_snapshots.c.observed_at.desc(),
)

sa.Index(
    "idx_agg_dim_lookup",
    agg_daily_dim.c.dim_type,
    agg_daily_dim.c.day,
    agg_daily_dim.c.dim_value,
)
sa.Index("idx_agg_rules_rule", agg_daily_rules.c.rule_code, agg_daily_rules.c.day)

sa.Index("idx_views_module", saved_views.c.module, saved_views.c.is_shared)
sa.Index("idx_mutations_created", mutation_operations.c.created_at.desc())

sa.Index("idx_audit_time", audit_log.c.created_at.desc())
sa.Index("idx_audit_actor", audit_log.c.actor_id, audit_log.c.created_at.desc())
sa.Index("idx_audit_action", audit_log.c.action, audit_log.c.created_at.desc())
sa.Index("idx_audit_target", audit_log.c.target_type, audit_log.c.created_at.desc())

sa.Index("idx_slow_time", slow_query_log.c.created_at.desc())
sa.Index("idx_upstream_time", upstream_call_log.c.created_at.desc())

sa.Index("idx_query_history_created", query_history.c.created_at.desc())
sa.Index("idx_query_history_status", query_history.c.status, query_history.c.created_at.desc())
sa.Index("idx_monitored_services_enabled", monitored_services.c.enabled)
sa.Index(
    "idx_service_probes_service_time",
    service_probe_snapshots.c.service_id,
    service_probe_snapshots.c.probed_at.desc(),
)
sa.Index("idx_service_probes_time", service_probe_snapshots.c.probed_at.desc())

TABLE_NAMES: tuple[str, ...] = tuple(metadata.tables.keys())
EXPECTED_TABLE_COUNT = 28


def row_to_dict(row: Any) -> dict[str, Any]:
    """Convert a SQLAlchemy Row/RowMapping into a plain dict."""
    return dict(row._mapping)


def rows_to_dicts(rows: Iterable[Any]) -> list[dict[str, Any]]:
    return [row_to_dict(row) for row in rows]


__all__ = [
    "EXPECTED_TABLE_COUNT",
    "TABLE_NAMES",
    "agg_daily_dim",
    "agg_daily_rules",
    "agg_daily_totals",
    "agg_sla_daily",
    "alert_thresholds",
    "audit_log",
    "datasources",
    "health_snapshots",
    "integrity_runs",
    "login_attempts",
    "metadata",
    "monitored_services",
    "mutation_operations",
    "query_history",
    "read_model_job_rules",
    "read_model_jobs",
    "read_model_tasks",
    "row_to_dict",
    "rows_to_dicts",
    "saved_queries",
    "saved_views",
    "schema_meta",
    "service_probe_snapshots",
    "sessions",
    "slow_query_log",
    "sync_state",
    "targets",
    "upstream_call_log",
    "users",
    "worker_attribution",
    "worker_snapshots",
]
