"""RBAC matrix, login/logout, CSRF, login rate limit, masking and kill switch."""

from __future__ import annotations

import csv
import io
import uuid
from typing import Any

import sqlalchemy as sa
from conftest import (  # type: ignore[import-not-found]
    ADMIN_PASSWORD,
    ADMIN_USERNAME,
    API,
    login,
)
from fastapi.testclient import TestClient

from app.store.models import read_model_jobs


def _job(
    container: Any,
    *,
    status: str,
    max_tasks: int = 10_000,
    min_violations: int = 0,
) -> dict[str, Any]:
    stmt = (
        sa.select(read_model_jobs)
        .where(
            read_model_jobs.c.status == status,
            read_model_jobs.c.task_total <= max_tasks,
            read_model_jobs.c.violations_total >= min_violations,
        )
        .order_by(read_model_jobs.c.src_created_at.desc())
        .limit(1)
    )
    with container.console_engine.connect() as conn:
        row = conn.execute(stmt).first()
    assert row is not None, f"no {status} job in the demo read model"
    return dict(row._mapping)


def _task(container: Any, *, status: str) -> dict[str, Any]:
    from app.store.models import read_model_tasks

    stmt = (
        sa.select(read_model_tasks)
        .where(read_model_tasks.c.status == status)
        .order_by(read_model_tasks.c.src_updated_at.desc())
        .limit(1)
    )
    with container.console_engine.connect() as conn:
        row = conn.execute(stmt).first()
    assert row is not None, f"no {status} task in the demo read model"
    return dict(row._mapping)


def test_login_logout_and_session(demo_client: TestClient) -> None:
    client = TestClient(demo_client.app)
    login(client, ADMIN_USERNAME, ADMIN_PASSWORD)
    session = client.get(f"{API}/auth/session")
    assert session.status_code == 200
    body = session.json()
    assert body["user"]["username"] == ADMIN_USERNAME
    assert body["auth_mode"] == "local"
    assert "read.core" in body["permissions"]
    headers = {"X-Ops-CSRF": client.cookies.get("ops_csrf")}
    assert client.post(f"{API}/auth/logout", headers=headers).status_code == 200
    assert client.get(f"{API}/auth/session").status_code == 401


def test_csrf_required_for_unsafe_methods(operator: TestClient) -> None:
    payload = {"module": "jobs", "name": f"csrf-{uuid.uuid4().hex[:8]}", "query": {}}
    missing = operator.post(f"{API}/views", json=payload)
    assert missing.status_code == 403
    assert missing.json()["error"]["code"] == "CSRF_INVALID"
    token = operator.cookies.get("ops_csrf")
    created = operator.post(
        f"{API}/views", json=payload, headers={"X-Ops-CSRF": token or ""}
    )
    assert created.status_code == 200
    view_id = created.json()["id"]
    assert (
        operator.delete(
            f"{API}/views/{view_id}", headers={"X-Ops-CSRF": token or ""}
        ).status_code
        == 200
    )


def test_login_rate_limit(demo_client: TestClient) -> None:
    client = TestClient(demo_client.app)
    username = f"rate-limit-{uuid.uuid4().hex[:8]}"
    for _ in range(5):
        response = client.post(
            f"{API}/auth/login",
            json={"username": username, "password": "definitely-wrong"},
        )
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "AUTH_INVALID"
    limited = client.post(
        f"{API}/auth/login",
        json={"username": username, "password": "definitely-wrong"},
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"


def test_rbac_matrix(
    viewer: TestClient,
    viewer_headers: dict[str, str],
    operator: TestClient,
    operator_headers: dict[str, str],
    admin: TestClient,
    admin_headers: dict[str, str],
    demo_container: Any,
) -> None:
    completed = _job(demo_container, status="COMPLETED", max_tasks=100)
    success_task = _task(demo_container, status="SUCCESS")
    job_id = str(completed["job_id"])
    task_id = str(success_task["task_id"])
    playground = {"sql_content": "select * from t", "dialect": "hive"}
    preflight = {"task_ids": [task_id]}
    retry = {"task_ids": [task_id], "operation_id": str(uuid.uuid4()), "confirm": True}
    cancel = {
        "confirm_job_id": job_id,
        "expected_status": "PROCESSING",
        "operation_id": str(uuid.uuid4()),
    }

    # Viewer: reads allowed, operator/admin surfaces forbidden.
    assert viewer.get(f"{API}/jobs").status_code == 200
    assert viewer.get(f"{API}/settings/thresholds").status_code == 200
    assert viewer.get(f"{API}/audit").status_code == 403
    assert viewer.get(f"{API}/diagnostics/slow-queries").status_code == 403
    assert viewer.get(f"{API}/users").status_code == 403
    assert viewer.put(
        f"{API}/settings/thresholds", headers=viewer_headers, json={"thresholds": {}}
    ).status_code == 403
    assert viewer.post(
        f"{API}/playground/check", headers=viewer_headers, json=playground
    ).status_code == 403
    assert viewer.get(f"{API}/tasks/{task_id}/result/lint").status_code == 403
    assert viewer.get(f"{API}/jobs/{job_id}/export.html").status_code == 403
    assert viewer.post(
        f"{API}/failures/retry/preflight", headers=viewer_headers, json=preflight
    ).status_code == 403
    assert viewer.post(
        f"{API}/failures/retry", headers=viewer_headers, json=retry
    ).status_code == 403
    assert viewer.post(
        f"{API}/jobs/{job_id}/cancel", headers=viewer_headers, json=cancel
    ).status_code == 403

    # Operator: tools + read.sql_text + mutations, not admin surfaces.
    assert operator.get(f"{API}/jobs").status_code == 200
    assert operator.get(f"{API}/audit").status_code == 403
    assert operator.get(f"{API}/diagnostics/slow-queries").status_code == 403
    assert operator.get(f"{API}/users").status_code == 403
    assert operator.put(
        f"{API}/settings/thresholds", headers=operator_headers, json={"thresholds": {}}
    ).status_code == 403
    assert operator.post(
        f"{API}/failures/retry/preflight", headers=operator_headers, json=preflight
    ).status_code == 200
    assert operator.post(
        f"{API}/playground/check", headers=operator_headers, json=playground
    ).status_code == 200
    html = operator.get(f"{API}/jobs/{job_id}/export.html")
    assert html.status_code == 200
    assert "attachment" in html.headers["content-disposition"]
    assert html.headers["content-security-policy"].startswith("sandbox")

    # Admin: everything.
    assert admin.get(f"{API}/audit").status_code == 200
    assert admin.get(f"{API}/diagnostics/slow-queries").status_code == 200
    assert admin.get(f"{API}/users").status_code == 200
    assert admin.put(
        f"{API}/settings/thresholds",
        headers=admin_headers,
        json={"thresholds": {"jobs_open_warn": 20}},
    ).status_code == 200


def test_viewer_masking_on_violations_and_csv(
    viewer: TestClient,
    operator: TestClient,
    demo_container: Any,
) -> None:
    completed = _job(
        demo_container, status="COMPLETED", max_tasks=100, min_violations=1
    )
    job_id = str(completed["job_id"])
    viewer_violations = viewer.get(
        f"{API}/jobs/{job_id}/violations", params={"page_size": 20}
    )
    assert viewer_violations.status_code == 200
    body = viewer_violations.json()
    assert body["items"], "expected violations for the masking test"
    assert body["masked"] is True
    for item in body["items"]:
        assert item["sql_line"] is None
        assert item["support"] is None
        assert item["masked"] is True

    operator_violations = operator.get(
        f"{API}/jobs/{job_id}/violations", params={"page_size": 20}
    )
    assert operator_violations.status_code == 200
    operator_items = operator_violations.json()["items"]
    assert operator_items
    assert any(item["sql_line"] for item in operator_items)
    assert not any(item.get("masked") for item in operator_items)

    viewer_csv = viewer.get(f"{API}/jobs/{job_id}/export.csv")
    assert viewer_csv.status_code == 200
    assert viewer_csv.headers.get("x-ops-masked") == "true"
    viewer_rows = list(csv.reader(io.StringIO(viewer_csv.content.decode("utf-8"))))
    assert viewer_rows[0][0].lstrip("﻿") == "job_id"
    assert len(viewer_rows) > 1
    assert all(row[-1] == "" for row in viewer_rows[1:])

    operator_csv = operator.get(f"{API}/jobs/{job_id}/export.csv")
    assert operator_csv.status_code == 200
    assert operator_csv.headers.get("x-ops-masked") is None
    operator_rows = list(csv.reader(io.StringIO(operator_csv.content.decode("utf-8"))))
    assert any(row[-1] for row in operator_rows[1:])


def test_kill_switch_disables_mutations(
    operator: TestClient,
    operator_headers: dict[str, str],
    demo_container: Any,
) -> None:
    success_task = _task(demo_container, status="FAILURE")
    body = {
        "task_ids": [str(success_task["task_id"])],
        "operation_id": str(uuid.uuid4()),
        "confirm": True,
    }
    demo_container.settings.mutations_enabled = False
    try:
        retry = operator.post(
            f"{API}/failures/retry", headers=operator_headers, json=body
        )
        assert retry.status_code == 403
        assert retry.json()["error"]["code"] == "MUTATIONS_DISABLED"
        preflight = operator.post(
            f"{API}/failures/retry/preflight",
            headers=operator_headers,
            json={"task_ids": body["task_ids"]},
        )
        assert preflight.status_code == 200
        assert operator.get(f"{API}/jobs").status_code == 200
    finally:
        demo_container.settings.mutations_enabled = True


def test_auth_activity_lists_own_entries(admin: TestClient) -> None:
    response = admin.get(f"{API}/auth/activity", params={"page_size": 10})
    assert response.status_code == 200
    body = response.json()
    assert body["items"]
    assert all(item["actor_name"] == ADMIN_USERNAME for item in body["items"])
    assert body["freshness"]["tier"] == "T1"
