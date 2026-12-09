"""End-to-end demo-mode coverage for every router endpoint (§9.1).

The suite drives the real demo stack: seeded service DB, poller-built read
model, demo upstream client, audit chain and all RBAC layers.
"""

from __future__ import annotations

import csv
import io
import uuid
from typing import Any

import sqlalchemy as sa
from conftest import API  # type: ignore[import-not-found]
from fastapi.testclient import TestClient

from app.store.models import read_model_jobs, read_model_tasks


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _job(
    container: Any,
    *,
    status: str | None = None,
    min_violations: int = 0,
    min_tasks: int = 0,
    max_tasks: int = 10_000,
    skip_ids: set[str] | None = None,
) -> dict[str, Any]:
    conditions = [
        read_model_jobs.c.violations_total >= min_violations,
        read_model_jobs.c.task_total >= min_tasks,
        read_model_jobs.c.task_total <= max_tasks,
    ]
    if status is not None:
        conditions.append(read_model_jobs.c.status == status)
    if skip_ids:
        conditions.append(read_model_jobs.c.job_id.not_in(list(skip_ids)))
    stmt = (
        sa.select(read_model_jobs)
        .where(*conditions)
        .order_by(read_model_jobs.c.src_created_at.desc())
        .limit(1)
    )
    with container.console_engine.connect() as conn:
        row = conn.execute(stmt).first()
    assert row is not None, f"no matching job (status={status})"
    return dict(row._mapping)


def _task(container: Any, *, status: str, min_violations: int = 0) -> dict[str, Any]:
    conditions = [read_model_tasks.c.status == status]
    if min_violations:
        conditions.append(read_model_tasks.c.total_violations > min_violations)
    stmt = (
        sa.select(read_model_tasks)
        .where(*conditions)
        .order_by(read_model_tasks.c.src_updated_at.desc())
        .limit(1)
    )
    with container.console_engine.connect() as conn:
        row = conn.execute(stmt).first()
    assert row is not None, f"no {status} task"
    return dict(row._mapping)


def _csv_rows(content: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(content.decode("utf-8"))))


# ---------------------------------------------------------------------------
# Meta, pulse, queue, workers, search
# ---------------------------------------------------------------------------
def test_meta_pulse_queue_workers_search(viewer: TestClient) -> None:
    health = viewer.get(f"{API}/healthz")
    assert health.status_code == 200 and health.json()["status"] == "ok"
    ready = viewer.get(f"{API}/readyz")
    assert ready.status_code == 200 and ready.json()["status"] == "ready"
    meta = viewer.get(f"{API}/meta").json()
    assert meta["demo_mode"] is True
    assert meta["auth_mode"] == "local"
    assert meta["api_version"] == "v1"

    pulse = viewer.get(f"{API}/pulse/overview")
    assert pulse.status_code == 200
    body = pulse.json()
    assert body["freshness"]["tier"] == "T0"
    assert set(body["queue"]) >= {"pending_total", "claimable", "running"}
    assert body["workers"]["total"] >= 8
    assert len(body["instances"]) >= 4
    assert isinstance(body["alerts"], list)
    assert body["kpis"]["jobs_open"]["value"] is not None
    assert isinstance(body["trends"], list) and body["trends"]

    summary = viewer.get(f"{API}/queue/summary")
    assert summary.status_code == 200
    queue = summary.json()
    assert queue["pending_total"] > 0
    assert queue["claimable"] <= queue["pending_total"]
    assert queue["degraded"] is False

    lanes = viewer.get(f"{API}/queue/lanes")
    assert lanes.status_code == 200
    lane_ids = [lane["id"] for lane in lanes.json()["lanes"]]
    assert lane_ids == ["claimable", "backoff", "running", "expired_lease", "null_lease"]
    claimable_lane = lanes.json()["lanes"][0]
    assert claimable_lane["count"] >= 0
    assert claimable_lane["samples"]

    throughput = viewer.get(f"{API}/queue/throughput", params={"window": "60m"})
    assert throughput.status_code == 200
    assert throughput.json()["window_seconds"] == 3600
    assert isinstance(throughput.json()["rows"], list)

    workers = viewer.get(f"{API}/workers")
    assert workers.status_code == 200
    items = workers.json()["items"]
    assert len(items) == 8
    worker_id = items[0]["worker_id"]
    detail = viewer.get(f"{API}/workers/{worker_id}")
    assert detail.status_code == 200
    assert detail.json()["worker"]["worker_id"] == worker_id
    assert isinstance(detail.json()["recent_tasks"], list)
    assert viewer.get(f"{API}/workers/does-not-exist").status_code == 404

    search = viewer.get(f"{API}/search", params={"q": "核心"})
    assert search.status_code == 200
    assert search.json()["products"]
    too_short = viewer.get(f"{API}/search", params={"q": "a"})
    assert too_short.status_code == 422
    assert too_short.json()["error"]["code"] == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# Instances
# ---------------------------------------------------------------------------
def test_instances_crud_and_check(
    demo_container: Any,
    admin: TestClient,
    admin_headers: dict[str, str],
    operator: TestClient,
    operator_headers: dict[str, str],
) -> None:
    listing = admin.get(f"{API}/instances")
    assert listing.status_code == 200
    assert len(listing.json()["items"]) >= 4
    first_id = listing.json()["items"][0]["target_id"]
    detail = admin.get(f"{API}/instances/{first_id}")
    assert detail.status_code == 200
    assert detail.json()["target_id"] == first_id
    history = admin.get(f"{API}/instances/{first_id}/history", params={"window": "24h"})
    assert history.status_code == 200
    assert history.json()["items"]

    check = operator.post(
        f"{API}/instances/{first_id}/check", headers=operator_headers
    )
    assert check.status_code == 200
    assert check.json()["overall_status"] in {"healthy", "warning"}

    blocked = admin.post(
        f"{API}/instances",
        headers=admin_headers,
        json={"name": f"ssrf-{uuid.uuid4().hex[:6]}", "base_url": "http://169.254.169.254/"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "TARGET_BLOCKED"

    name = f"test-instance-{uuid.uuid4().hex[:8]}"
    created = admin.post(
        f"{API}/instances",
        headers=admin_headers,
        json={
            "name": name,
            "base_url": " http://127.0.0.1:8123/api/v1/health/ ",
            "enabled": True,
        },
    )
    assert created.status_code == 200
    created_body = created.json()
    # Pasted health URLs are normalized to their origin...
    assert created_body["base_url"] == "http://127.0.0.1:8123"
    # ...and creation runs a live health check so the user sees live status.
    assert created_body["overall_status"] in {"healthy", "warning"}
    assert created_body["checked_at"]
    target_id = created_body["target_id"]
    try:
        patched = admin.patch(
            f"{API}/instances/{target_id}",
            headers=admin_headers,
            json={"enabled": False},
        )
        assert patched.status_code == 200
        assert patched.json()["enabled"] is False
        assert admin.get(f"{API}/instances/{target_id}").status_code == 200
        # Re-enabling triggers an immediate live health check before returning.
        reenabled = admin.patch(
            f"{API}/instances/{target_id}",
            headers=admin_headers,
            json={"enabled": True},
        )
        assert reenabled.status_code == 200
        assert reenabled.json()["enabled"] is True
        assert reenabled.json()["overall_status"] in {"healthy", "warning"}
        assert reenabled.json()["checked_at"] != created_body["checked_at"]
    finally:
        deleted = admin.delete(f"{API}/instances/{target_id}", headers=admin_headers)
        assert deleted.status_code == 200 and deleted.json()["ok"] is True
    assert admin.get(f"{API}/instances/{target_id}").status_code == 404


# ---------------------------------------------------------------------------
# Jobs: browse, detail, tasks, timeline, statistics, violations, diff, exports
# ---------------------------------------------------------------------------
def test_jobs_browse_detail_and_exports(
    demo_container: Any,
    viewer: TestClient,
    admin: TestClient,
) -> None:
    listing = viewer.get(f"{API}/jobs", params={"page_size": 5})
    assert listing.status_code == 200
    envelope = listing.json()
    assert len(envelope["items"]) == 5
    assert envelope["total"] > 0
    assert envelope["freshness"]["tier"] == "T1"
    assert envelope["degraded"] is False

    failed = viewer.get(f"{API}/jobs", params={"status": "FAILED", "page_size": 10})
    assert failed.status_code == 200
    assert all(item["status"] == "FAILED" for item in failed.json()["items"])

    sorted_jobs = viewer.get(
        f"{API}/jobs", params={"sort": "failure_rate", "order": "asc", "page_size": 5}
    )
    assert sorted_jobs.status_code == 200
    problematic = viewer.get(f"{API}/jobs", params={"only_problematic": "true"})
    assert problematic.status_code == 200

    assert viewer.get(f"{API}/jobs", params={"status": "NOPE"}).status_code == 422
    assert viewer.get(f"{API}/jobs", params={"page_size": 101}).status_code == 422

    job = _job(demo_container, status="COMPLETED", min_violations=1, max_tasks=100)
    job_id = str(job["job_id"])
    detail = viewer.get(f"{API}/jobs/{job_id}")
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["job"]["job_id"] == job_id
    assert detail_body["source_path"]
    assert detail_body["freshness"]["tier"] == "T0"
    assert "eta_s" in detail_body["job"]
    assert set(detail_body["expansion"]) >= {
        "lease_expires_at",
        "started_at",
        "lease_remaining_s",
        "expired",
        "null_lease",
    }
    phases = [phase["phase"] for phase in detail_body["timeline"]]
    assert phases == ["ACCEPTED", "EXPANDING", "PROCESSING", "FINALIZING", "TERMINAL"]

    tasks_first = viewer.get(f"{API}/jobs/{job_id}/tasks", params={"page_size": 2})
    assert tasks_first.status_code == 200
    first_page = tasks_first.json()
    assert len(first_page["items"]) == 2
    assert first_page["has_next"] is True
    assert first_page["next_cursor"]
    tasks_second = viewer.get(
        f"{API}/jobs/{job_id}/tasks",
        params={"page_size": 2, "cursor": first_page["next_cursor"]},
    )
    assert tasks_second.status_code == 200
    assert tasks_second.json()["items"][0]["task_id"] != first_page["items"][0]["task_id"]
    bad_cursor = viewer.get(
        f"{API}/jobs/{job_id}/tasks", params={"cursor": "not-a-cursor"}
    )
    assert bad_cursor.status_code == 422

    timeline = viewer.get(f"{API}/jobs/{job_id}/timeline")
    assert timeline.status_code == 200
    assert len(timeline.json()["timeline"]) == 5

    statistics = viewer.get(f"{API}/jobs/{job_id}/statistics")
    assert statistics.status_code == 200
    assert statistics.json()["job_id"] == job_id
    assert isinstance(statistics.json()["top_rules"], list)
    assert statistics.json()["freshness"]["tier"] == "T1"

    violations = viewer.get(f"{API}/jobs/{job_id}/violations", params={"page_size": 5})
    assert violations.status_code == 200
    assert violations.json()["items"]

    other = _job(
        demo_container,
        status="COMPLETED",
        min_violations=1,
        max_tasks=100,
        skip_ids={job_id},
    )
    diff = viewer.get(
        f"{API}/jobs/{job_id}/diff", params={"against": other["job_id"]}
    )
    assert diff.status_code == 200
    diff_body = diff.json()
    assert diff_body["verdict"] in {"regression", "improvement", "neutral"}
    assert set(diff_body["delta"]) == {
        "blocker",
        "critical",
        "major",
        "minor",
        "info",
        "unknown",
    }

    jobs_csv = viewer.get(f"{API}/jobs/export.csv", params={"status": "FAILED"})
    assert jobs_csv.status_code == 200
    rows = _csv_rows(jobs_csv.content)
    assert rows[0][0].lstrip("﻿") == "job_id"
    assert len(rows) > 1

    large = _job(demo_container, status="COMPLETED", min_tasks=101)
    html = admin.get(f"{API}/jobs/{large['job_id']}/export.html")
    assert html.status_code == 502
    assert html.json()["error"]["code"] == "EXPORT_GENERATION_FAILED"
    assert html.json()["error"]["details"]["upstream"]


def test_cancel_compare_and_act_and_idempotency(
    demo_container: Any,
    operator: TestClient,
    operator_headers: dict[str, str],
    admin: TestClient,
) -> None:
    job = _job(demo_container, status="PROCESSING")
    job_id = str(job["job_id"])
    wrong = {
        "confirm_job_id": job_id,
        "expected_status": "ACCEPTED",
        "operation_id": str(uuid.uuid4()),
    }
    conflict = operator.post(
        f"{API}/jobs/{job_id}/cancel", headers=operator_headers, json=wrong
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "CONFLICT_STATE_CHANGED"

    operation_id = str(uuid.uuid4())
    body = {
        "confirm_job_id": job_id,
        "expected_status": "PROCESSING",
        "operation_id": operation_id,
    }
    success = operator.post(
        f"{API}/jobs/{job_id}/cancel", headers=operator_headers, json=body
    )
    assert success.status_code == 200, success.text
    result = success.json()
    assert result["job_id"] == job_id
    assert isinstance(result["cancelled_tasks"], int)
    assert isinstance(result["running_tasks"], int)
    assert isinstance(result["audit_id"], int)

    replay = operator.post(
        f"{API}/jobs/{job_id}/cancel", headers=operator_headers, json=body
    )
    assert replay.status_code == 409
    assert replay.json()["error"]["code"] == "IDEMPOTENCY_REPLAY"
    assert replay.json()["error"]["details"]["stored_response"]["job_id"] == job_id

    blocked_audit = admin.get(
        f"{API}/audit", params={"action": "job.cancel", "result": "blocked"}
    )
    assert blocked_audit.status_code == 200
    assert blocked_audit.json()["items"]


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------
def test_task_detail_violations_and_lint(
    demo_container: Any,
    viewer: TestClient,
    operator: TestClient,
) -> None:
    task = _task(demo_container, status="SUCCESS", min_violations=1)
    task_id = str(task["task_id"])
    detail = viewer.get(f"{API}/tasks/{task_id}")
    assert detail.status_code == 200
    assert detail.json()["task_id"] == task_id
    assert detail.json()["status"] == "SUCCESS"
    assert detail.json()["queue_wait_ms"] is not None
    assert detail.json()["processing_ms"] is not None

    violations = viewer.get(f"{API}/tasks/{task_id}/violations")
    assert violations.status_code == 200
    assert violations.json()["items"]
    assert violations.json()["items"][0]["sql_line"] is None

    lint = operator.get(f"{API}/tasks/{task_id}/result/lint")
    assert lint.status_code == 200
    assert lint.json()["task_id"] == task_id
    assert lint.json()["lines"]
    assert isinstance(lint.json()["parse_warnings"], list)
    assert viewer.get(f"{API}/tasks/task-does-not-exist").status_code == 404


# ---------------------------------------------------------------------------
# Failures: triage, summary, preflight, retry, audit
# ---------------------------------------------------------------------------
def test_failures_triage_preflight_retry_and_audit(
    demo_container: Any,
    viewer: TestClient,
    operator: TestClient,
    operator_headers: dict[str, str],
    admin: TestClient,
) -> None:
    listing = viewer.get(f"{API}/failures", params={"page_size": 10})
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert items
    assert all(item["status"] == "FAILURE" for item in items)
    assert all(item["retryable"] is True for item in items)
    assert listing.json()["freshness"]["tier"] == "T1"

    summary = viewer.get(f"{API}/failures/summary", params={"window": "7d"})
    assert summary.status_code == 200
    summary_body = summary.json()
    assert summary_body["by_class"]
    assert summary_body["top_errors"]
    assert summary_body["by_product"]
    assert viewer.get(f"{API}/failures/summary", params={"window": "90d"}).status_code == 422

    failure = _task(demo_container, status="FAILURE")
    success = _task(demo_container, status="SUCCESS")
    preflight = operator.post(
        f"{API}/failures/retry/preflight",
        headers=operator_headers,
        json={"task_ids": [failure["task_id"], success["task_id"]]},
    )
    assert preflight.status_code == 200
    preflight_body = preflight.json()
    assert [item["task_id"] for item in preflight_body["eligible"]] == [
        failure["task_id"]
    ]
    assert preflight_body["ineligible"][0]["reason"] == "STATUS_NOT_FAILURE"
    assert "RETRY_DELETES_VIOLATIONS" in preflight_body["warnings"]
    assert "JOB_STATUS_BECOMES_PROCESSING" in preflight_body["warnings"]

    retry = operator.post(
        f"{API}/failures/retry",
        headers=operator_headers,
        json={
            "task_ids": [failure["task_id"]],
            "operation_id": str(uuid.uuid4()),
            "confirm": True,
        },
    )
    assert retry.status_code == 200, retry.text
    retry_body = retry.json()
    assert retry_body["submitted"] == [failure["task_id"]]
    assert retry_body["failed_submissions"] == []
    assert isinstance(retry_body["audit_id"], int)
    assert retry_body["duration_ms"] >= 0

    limited = operator.post(
        f"{API}/failures/retry",
        headers=operator_headers,
        json={
            "task_ids": [success["task_id"]],
            "operation_id": str(uuid.uuid4()),
            "confirm": True,
        },
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"

    blocked_retry = admin.get(
        f"{API}/audit", params={"action": "failure.retry", "result": "blocked"}
    )
    assert blocked_retry.status_code == 200
    assert blocked_retry.json()["items"]

    audit_list = admin.get(f"{API}/audit", params={"action": "failure.retry"})
    assert audit_list.status_code == 200
    assert audit_list.json()["items"]
    audit_id = audit_list.json()["items"][0]["id"]
    entry = admin.get(f"{API}/audit/{audit_id}")
    assert entry.status_code == 200
    assert entry.json()["action"] == "failure.retry"
    verify = admin.get(f"{API}/audit/verify")
    assert verify.status_code == 200 and verify.json()["ok"] is True
    export = admin.get(f"{API}/audit/export.csv")
    assert export.status_code == 200
    export_rows = _csv_rows(export.content)
    assert export_rows[0][0].lstrip("﻿") == "id"
    assert len(export_rows) > 1


# ---------------------------------------------------------------------------
# Analytics and rules
# ---------------------------------------------------------------------------
def test_analytics_and_rules(viewer: TestClient) -> None:
    trends = viewer.get(f"{API}/analytics/trends", params={"window": "7d"})
    assert trends.status_code == 200
    body = trends.json()
    assert body["window"] == "7d"
    assert body["points"]
    point = body["points"][0]
    assert set(point) >= {
        "day",
        "jobs",
        "tasks",
        "violations",
        "blocking",
        "unmapped",
        "clean_files",
        "failure_rate",
        "clean_rate",
    }
    assert viewer.get(f"{API}/analytics/trends", params={"window": "14d"}).status_code == 200
    assert viewer.get(f"{API}/analytics/trends", params={"window": "2d"}).status_code == 422

    scorecards = viewer.get(
        f"{API}/analytics/scorecards", params={"dim": "product", "window": "30d"}
    )
    assert scorecards.status_code == 200
    assert scorecards.json()["rows"]
    assert viewer.get(
        f"{API}/analytics/scorecards", params={"dim": "user"}
    ).status_code == 200
    assert viewer.get(
        f"{API}/analytics/scorecards", params={"dim": "nope"}
    ).status_code == 422

    sla = viewer.get(f"{API}/analytics/sla", params={"group_by": "dialect"})
    assert sla.status_code == 200
    assert sla.json()["rows"]
    assert viewer.get(f"{API}/analytics/sla", params={"group_by": "nope"}).status_code == 422

    rules = viewer.get(f"{API}/analytics/rules", params={"limit": 20})
    assert rules.status_code == 200
    assert rules.json()["rows"]

    export = viewer.get(f"{API}/analytics/export.csv", params={"window": "7d"})
    assert export.status_code == 200
    export_rows = _csv_rows(export.content)
    assert export_rows[0][0].lstrip("﻿") == "day"
    assert len(export_rows) > 1

    catalog = viewer.get(f"{API}/rules")
    assert catalog.status_code == 200
    items = catalog.json()["items"]
    assert len(items) >= 10
    by_code = {item["rule_code"]: item for item in items}
    assert by_code["RF02"]["matched_by"]["hive"] == "exact"
    assert by_code["L010"]["matched_by"]["ansi"] == "all"
    assert by_code["L002"]["is_active"] is False
    assert by_code["RF02"]["effective_dialects"]

    gaps = viewer.get(f"{API}/rules/gaps", params={"window": "7d"})
    assert gaps.status_code == 200
    gaps_body = gaps.json()
    assert set(gaps_body) >= {
        "fired_unmapped",
        "catalog_never_fired",
        "requested_never_fired",
        "null_severity_share",
        "null_appealed_count",
    }
    assert gaps_body["fired_unmapped"]
    never_fired = {item["rule_code"] for item in gaps_body["catalog_never_fired"]}
    assert "L031" in never_fired
    assert isinstance(gaps_body["null_severity_share"], float)

    detail = viewer.get(f"{API}/rules/RF02")
    assert detail.status_code == 200
    assert detail.json()["rule"]["rule_code"] == "RF02"
    assert detail.json()["usage"]["hits"] >= 0
    unknown = viewer.get(f"{API}/rules/NOTAREALRULE")
    assert unknown.status_code == 200
    assert unknown.json()["rule"]["in_catalog"] is False


# ---------------------------------------------------------------------------
# Integrity, clock, playground
# ---------------------------------------------------------------------------
def test_integrity_clock_and_playground(
    operator: TestClient,
    operator_headers: dict[str, str],
    viewer: TestClient,
    demo_container: Any,
) -> None:
    integrity = viewer.get(f"{API}/integrity")
    assert integrity.status_code == 200
    body = integrity.json()
    assert body["status"] == "done"
    check_ids = {check["id"] for check in body["checks"]}
    assert check_ids == {
        "stuck_expansion",
        "unreclaimable_task_lease",
        "unreclaimable_expansion_lease",
        "finalizing_lag",
        "success_without_result_path",
        "severity_counter_mismatch",
        "violation_job_mismatch",
    }
    assert body["clock"] is not None

    clock = viewer.get(f"{API}/integrity/clock")
    assert clock.status_code == 200
    assert clock.json()["verdict"] in {"ok", "skew_detected", "unknown"}
    assert clock.json()["console_utc_now"].endswith("Z")

    forced = operator.post(f"{API}/integrity/run", headers=operator_headers)
    assert forced.status_code == 200
    assert forced.json()["status"] == "done"
    assert forced.json()["checks"]

    playground = operator.post(
        f"{API}/playground/check",
        headers=operator_headers,
        json={"sql_content": "select * from t where x=1  \n", "dialect": "hive"},
    )
    assert playground.status_code == 200
    body = playground.json()
    assert body["dialect"] == "hive"
    assert body["line_count"] >= 1
    assert body["lines"]
    assert set(body["lines"][0]) >= {
        "line_no",
        "codes",
        "rules",
        "severity_levels",
        "description_merged",
    }

    invalid = operator.post(
        f"{API}/playground/check",
        headers=operator_headers,
        json={"sql_content": "select 1", "dialect": "mysql"},
    )
    assert invalid.status_code == 422

    oversized = operator.post(
        f"{API}/playground/check",
        headers=operator_headers,
        json={"sql_content": "a" * (1024 * 1024 + 1), "dialect": "hive"},
    )
    assert oversized.status_code == 422

    demo_container.settings.playground_enabled = False
    try:
        disabled = operator.post(
            f"{API}/playground/check",
            headers=operator_headers,
            json={"sql_content": "select 1", "dialect": "hive"},
        )
        assert disabled.status_code == 403
    finally:
        demo_container.settings.playground_enabled = True


# ---------------------------------------------------------------------------
# Views, users, settings, diagnostics
# ---------------------------------------------------------------------------
def test_views_users_settings_diagnostics(
    admin: TestClient,
    admin_headers: dict[str, str],
    viewer: TestClient,
    viewer_headers: dict[str, str],
) -> None:
    # Saved views: owner CRUD and admin-shared visibility.
    name = f"view-{uuid.uuid4().hex[:8]}"
    created = viewer.post(
        f"{API}/views",
        headers=viewer_headers,
        json={"module": "jobs", "name": name, "query": {"status": ["FAILED"]}},
    )
    assert created.status_code == 200
    view_id = created.json()["id"]
    assert created.json()["owner_id"] is not None
    listing = viewer.get(f"{API}/views", params={"module": "jobs"})
    assert listing.status_code == 200
    assert any(item["id"] == view_id for item in listing.json()["items"])
    patched = viewer.patch(
        f"{API}/views/{view_id}",
        headers=viewer_headers,
        json={"name": name + "-renamed"},
    )
    assert patched.status_code == 200
    assert patched.json()["name"].endswith("-renamed")
    forbidden_share = viewer.post(
        f"{API}/views",
        headers=viewer_headers,
        json={"module": "jobs", "name": name + "-shared", "query": {}, "is_shared": True},
    )
    assert forbidden_share.status_code == 403
    shared = admin.post(
        f"{API}/views",
        headers=admin_headers,
        json={"module": "jobs", "name": name + "-shared", "query": {}, "is_shared": True},
    )
    assert shared.status_code == 200
    shared_id = shared.json()["id"]
    viewer_shared = viewer.get(f"{API}/views", params={"module": "jobs"})
    assert any(item["id"] == shared_id for item in viewer_shared.json()["items"])
    assert viewer.delete(f"{API}/views/{view_id}", headers=viewer_headers).status_code == 200
    assert admin.delete(f"{API}/views/{shared_id}", headers=admin_headers).status_code == 200

    # Users: create/update/reset/delete + last-admin guards.
    users = admin.get(f"{API}/users")
    assert users.status_code == 200
    assert users.json()["items"]
    username = f"user-{uuid.uuid4().hex[:8]}"
    created_user = admin.post(
        f"{API}/users",
        headers=admin_headers,
        json={
            "username": username,
            "display_name": "Test User",
            "password": "initial-pass-123",
            "role": "viewer",
        },
    )
    assert created_user.status_code == 200
    user_id = created_user.json()["id"]
    try:
        patched_user = admin.patch(
            f"{API}/users/{user_id}",
            headers=admin_headers,
            json={"role": "operator", "display_name": "Renamed User"},
        )
        assert patched_user.status_code == 200
        assert patched_user.json()["role"] == "operator"
        reset = admin.post(
            f"{API}/users/{user_id}/reset-password", headers=admin_headers
        )
        assert reset.status_code == 200
        assert reset.json()["user_id"] == user_id
        assert len(reset.json()["password"]) >= 8
    finally:
        assert admin.delete(
            f"{API}/users/{user_id}", headers=admin_headers
        ).status_code == 200

    session = admin.get(f"{API}/auth/session").json()
    admin_id = session["user"]["id"]
    demote = admin.patch(
        f"{API}/users/{admin_id}", headers=admin_headers, json={"role": "viewer"}
    )
    assert demote.status_code == 422
    delete_self = admin.delete(f"{API}/users/{admin_id}", headers=admin_headers)
    assert delete_self.status_code == 422

    # Thresholds + rollup recompute.
    thresholds = admin.get(f"{API}/settings/thresholds")
    assert thresholds.status_code == 200
    assert "jobs_open_warn" in thresholds.json()["thresholds"]
    updated = admin.put(
        f"{API}/settings/thresholds",
        headers=admin_headers,
        json={"thresholds": {"jobs_open_warn": 25, "failure_rate_warn": 0.2}},
    )
    assert updated.status_code == 200
    assert updated.json()["thresholds"]["jobs_open_warn"] == 25
    reread = admin.get(f"{API}/settings/thresholds")
    assert reread.json()["thresholds"]["failure_rate_warn"] == 0.2
    recompute = admin.post(
        f"{API}/settings/rollups/recompute",
        headers=admin_headers,
        params={"days": 1},
    )
    assert recompute.status_code == 200
    assert recompute.json()["ok"] is True

    slow = admin.get(f"{API}/diagnostics/slow-queries")
    assert slow.status_code == 200
    assert slow.json()["freshness"]["tier"] == "T1"
    upstream = admin.get(f"{API}/diagnostics/upstream-calls")
    assert upstream.status_code == 200
    assert isinstance(upstream.json()["items"], list)

    verify = admin.get(f"{API}/audit/verify")
    assert verify.status_code == 200 and verify.json()["ok"] is True


# ---------------------------------------------------------------------------
# Demo reset (last: it reseeds the whole demo stack)
# ---------------------------------------------------------------------------
def test_demo_reset(admin: TestClient, admin_headers: dict[str, str]) -> None:
    response = admin.post(f"{API}/demo/reset", headers=admin_headers)
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True
    assert admin.get(f"{API}/jobs").status_code == 200
    verify = admin.get(f"{API}/audit/verify")
    assert verify.status_code == 200 and verify.json()["ok"] is True
    # Audit history (including demo.reset) survives a reset.
    audit = admin.get(f"{API}/audit", params={"action": "demo.reset"})
    assert audit.status_code == 200 and audit.json()["items"]


# ---------------------------------------------------------------------------
# Degraded source-down mode and SPA fallback
# ---------------------------------------------------------------------------
def test_degraded_source_down_mode(degraded_client: TestClient) -> None:
    client = degraded_client
    assert client.get(f"{API}/healthz").status_code == 200
    assert client.get(f"{API}/readyz").status_code == 200
    meta = client.get(f"{API}/meta").json()
    assert meta["demo_mode"] is False

    jobs = client.get(f"{API}/jobs")
    assert jobs.status_code == 200
    assert jobs.json()["items"] == []
    assert jobs.json()["degraded"] is True
    assert jobs.headers.get("x-ops-degraded") == "1"

    pulse = client.get(f"{API}/pulse/overview")
    assert pulse.status_code == 200
    assert pulse.json()["degraded"] is True
    assert pulse.json()["queue"]["degraded"] is True
    assert client.get(f"{API}/queue/summary").status_code == 503
    assert (
        client.get(f"{API}/queue/summary").json()["error"]["code"]
        == "DEGRADED_READ_MODEL_ONLY"
    )
    assert client.get(f"{API}/queue/lanes").status_code == 503

    workers = client.get(f"{API}/workers")
    assert workers.status_code == 200 and workers.json()["degraded"] is True
    assert client.get(f"{API}/instances").status_code == 200
    assert client.get(f"{API}/failures").status_code == 200
    assert client.get(f"{API}/failures/summary").status_code == 200
    assert client.get(f"{API}/analytics/trends").status_code == 200
    assert client.get(f"{API}/analytics/scorecards").status_code == 200
    rules = client.get(f"{API}/rules")
    assert rules.status_code == 200 and rules.json()["items"] == []
    assert client.get(f"{API}/rules/gaps").status_code == 200
    integrity = client.get(f"{API}/integrity")
    assert integrity.status_code == 200
    assert len(integrity.json()["checks"]) == 7
    clock = client.get(f"{API}/integrity/clock")
    assert clock.status_code == 200 and clock.json()["verdict"] == "unknown"
    assert client.get(f"{API}/search", params={"q": "ab"}).status_code == 200
    assert client.get(f"{API}/audit").status_code == 200
    assert client.get(f"{API}/jobs/job-00000000-0000-4000-8000-000000000000").status_code == 404
    assert client.get(f"{API}/tasks/task-00000000-0000-4000-8000-000000000000").status_code == 404

    # Every failure mode above is an envelope, never a 500.
    assert client.get(f"{API}/queue/summary").json()["error"]["request_id"]

    # Demo reset is demo-mode only.
    csrf = {"X-Ops-CSRF": client.cookies.get("ops_csrf")}
    demo_reset = client.post(f"{API}/demo/reset", headers=csrf)
    assert demo_reset.status_code == 403
    assert demo_reset.json()["error"]["code"] == "FORBIDDEN"

    # SPA + HTML5 history fallback + API 404 JSON.
    spa = client.get("/dashboard")
    assert spa.status_code == 200
    assert "ops spa" in spa.text
    assert client.get("/").status_code == 200
    asset = client.get("/assets/app.js")
    assert asset.status_code == 200 and "console.log" in asset.text
    missing_asset = client.get("/assets/missing.js")
    assert missing_asset.status_code == 404
    unknown_api = client.get(f"{API}/does-not-exist")
    assert unknown_api.status_code == 404
    assert unknown_api.json()["error"]["code"] == "NOT_FOUND"
