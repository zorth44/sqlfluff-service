"""Banned-construct scanner and SELECT-only source guard tests (§5.2, §5.8)."""

from __future__ import annotations

import ast
import re
from datetime import datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.sql import Select

from app.source import queries
from app.source.guard import (
    SourceWriteAttempt,
    ensure_select_only,
    first_keyword,
    install_select_only_guard,
)

QUERIES_PATH = Path(__file__).resolve().parents[2] / "backend" / "app" / "source" / "queries.py"

BANNED_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bNOW\s*\(",
        r"\bCURRENT_TIMESTAMP\b",
        r"\bCURDATE\s*\(",
        r"\bCURTIME\s*\(",
        r"\bUTC_TIMESTAMP\s*\(",
        r"\bDATE_(ADD|SUB)\s*\(",
        r"\bDATEDIFF\s*\(",
        r"\bTIMESTAMPDIFF\s*\(",
        r"\bUNIX_TIMESTAMP\s*\(",
        r"\bFROM_UNIXTIME\s*\(",
        r"\bJSON_(EXTRACT|UNQUOTE|VALUE)\s*\(",
        r"\bINTERVAL\b",
        r"\btime\.time\s*\(",
        r"\.text\s*\(",
    )
)


def _string_constants(tree: ast.AST) -> list[str]:
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def test_banned_construct_scanner_over_queries_module() -> None:
    source = QUERIES_PATH.read_text(encoding="utf-8")
    for pattern in BANNED_PATTERNS:
        assert not pattern.search(source), f"banned construct {pattern.pattern!r} in queries.py"
    tree = ast.parse(source)
    for literal in _string_constants(tree):
        for pattern in BANNED_PATTERNS:
            assert not pattern.search(literal), (
                f"banned construct {pattern.pattern!r} in string literal {literal!r}"
            )


def _all_statements() -> list[Select[object]]:
    now = datetime(2026, 1, 1, 12, 0, 0)
    marker = "跳过无效的SQL文件"
    return [
        queries.jobs_after_row_id(0, 10),
        queries.jobs_nonterminal(10),
        queries.jobs_by_ids(["job-1"]),
        queries.task_aggregates(["job-1"], marker),
        queries.tasks_non_success(["job-1"], 10),
        queries.all_tasks_for_job("job-1", limit=10),
        queries.job_rule_summary("job-1"),
        queries.in_progress_tasks(10),
        queries.workers(10),
        queries.queue_pending_total(),
        queries.queue_claimable(now),
        queries.queue_backoff(now),
        queries.queue_running(),
        queries.queue_expired(now),
        queries.queue_null_lease(),
        queries.oldest_pending(),
        queries.claim_rate_60s(now),
        queries.lane_claimable(now, 10),
        queries.lane_backoff(now, 10),
        queries.lane_running(10),
        queries.lane_expired(now, 10),
        queries.lane_null_lease(10),
        queries.job_header("job-1"),
        queries.job_tasks_page("job-1", limit=10),
        queries.task_detail("task-1"),
        queries.task_statuses(["task-1"]),
        queries.task_violations("task-1", after_id=0, limit=10),
        queries.job_violations_page("job-1", after_id=0, limit=10),
        queries.rule_definitions_all(10),
        queries.backfill_jobs_batch(0, 10),
        queries.backfill_tasks_batch("job-1", limit=10),
        queries.stuck_accepted(now, 10),
        queries.stuck_expanding(now, 10),
        queries.unreclaimable_task_lease(10),
        queries.unreclaimable_expansion_lease(10),
        queries.finalizing_lag(now, 10),
        queries.violation_job_mismatch(["job-1"], 10),
        queries.recent_terminal_job_ids(10),
        queries.clock_canary_samples(10),
    ]


def test_every_source_statement_is_a_select() -> None:
    statements = _all_statements()
    assert len(statements) == 39
    for statement in statements:
        assert isinstance(statement, Select), type(statement)


def test_select_only_guard_blocks_writes() -> None:
    engine = sa.create_engine("sqlite://", poolclass=sa.pool.StaticPool)
    install_select_only_guard(engine)
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT 1").scalar_one() == 1
        for statement in (
            "INSERT INTO x VALUES (1)",
            "UPDATE x SET y = 1",
            "DELETE FROM x",
            "DROP TABLE x",
        ):
            with pytest.raises(SourceWriteAttempt):
                conn.exec_driver_sql(statement)
    engine.dispose()


def test_keyword_detection_skips_comments() -> None:
    assert first_keyword("-- comment\n SELECT 1") == "SELECT"
    assert first_keyword("/* hi */\nWITH a AS (SELECT 1) SELECT * FROM a") == "WITH"
    assert first_keyword("   # mysql comment\nSHOW TABLES") == "SHOW"
    assert first_keyword("(SELECT 1)") == "SELECT"
    ensure_select_only("SELECT 1")
    with pytest.raises(SourceWriteAttempt):
        ensure_select_only("TRUNCATE TABLE linting_jobs")
