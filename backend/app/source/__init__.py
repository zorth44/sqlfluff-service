"""Read-only source layer for ``sqlfluff-service`` (§5).

Nothing in this package writes to the source database: the engine is
configured read-only at the session level, a cursor guard rejects non-SELECT
statements, and every statement is defined in :mod:`app.source.queries`.
"""

from __future__ import annotations

from .budget import (
    BreakerState,
    CircuitBreaker,
    CircuitOpenError,
    QueryBudget,
    QueryResult,
    SourceBudgetExceededError,
    SourceError,
    SourceQueryError,
    SourceTimeoutError,
    SourceUnavailableError,
)
from .dialect import (
    DIALECT_MYSQL,
    DIALECT_NONE,
    DIALECT_SQLITE,
    SourceClockError,
)
from .engine import (
    SourceEngineInfo,
    create_source_engine,
    create_source_engine_gracefully,
    create_writable_sqlite_engine,
    dispose_source_engine,
    probe_source,
)
from .guard import SourceWriteAttempt, ensure_select_only, install_select_only_guard
from .integrity import clock_report, run_all_checks
from .repo import SourceRepo, enrich_task_row, normalize_row, worker_id_from_claim
from .schema import (
    create_source_schema,
    drop_source_schema,
    linting_jobs,
    linting_tasks,
    linting_violations,
    metadata,
    rule_definitions,
    worker_registry,
)

__all__ = [
    "BreakerState",
    "CircuitBreaker",
    "CircuitOpenError",
    "DIALECT_MYSQL",
    "DIALECT_NONE",
    "DIALECT_SQLITE",
    "QueryBudget",
    "QueryResult",
    "SourceBudgetExceededError",
    "SourceClockError",
    "SourceEngineInfo",
    "SourceError",
    "SourceQueryError",
    "SourceRepo",
    "SourceTimeoutError",
    "SourceUnavailableError",
    "SourceWriteAttempt",
    "clock_report",
    "create_source_engine",
    "create_source_engine_gracefully",
    "create_source_schema",
    "create_writable_sqlite_engine",
    "dispose_source_engine",
    "drop_source_schema",
    "ensure_select_only",
    "enrich_task_row",
    "install_select_only_guard",
    "linting_jobs",
    "linting_tasks",
    "linting_violations",
    "metadata",
    "normalize_row",
    "probe_source",
    "rule_definitions",
    "run_all_checks",
    "worker_id_from_claim",
    "worker_registry",
]
