"""Explorer workbench, read-only SQL console, plugin registry and Service Hub."""

from __future__ import annotations

import csv
import io
import json
import threading
import uuid
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
import sqlalchemy as sa
from conftest import API  # type: ignore[import-not-found]
from fastapi.testclient import TestClient

from app.store.models import read_model_jobs, read_model_tasks

HEALTH_PAYLOAD: dict[str, Any] = {
    "status": "healthy",
    "version": "9.9.9",
    "environment": "test",
    "checks": {
        "database": {"status": "healthy", "message": "数据库连接正常"},
        "workers": {"status": "healthy", "workers": []},
        "nfs": {"status": "healthy"},
        "disk_space": {"status": "healthy", "usage_percent": 10.0},
        "system_resources": {"status": "healthy", "cpu_usage_percent": 5.0},
        "configuration": {"status": "healthy"},
    },
}


class _ProbeHandler(BaseHTTPRequestHandler):
    """Tiny internal-service stub for http_generic and sqlfluff probes."""

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path == "/health":
            self._send(200, {"status": "ok", "service": "config-center"})
        elif self.path == "/api/v1/health":
            self._send(200, HEALTH_PAYLOAD)
        elif self.path == "/slow-health":
            self._send(200, {"status": "ok"})
        elif self.path == "/fail":
            self._send(500, {"status": "error"})
        else:
            self._send(404, {"detail": "not found"})

    def do_HEAD(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path == "/health":
            self._send(200, None, body=False)
        else:
            self._send(404, None, body=False)

    def _send(self, status: int, payload: Any, *, body: bool = True) -> None:
        data = b"" if payload is None else json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(data)

    def log_message(self, *_args: Any) -> None:  # silence test output
        return


@pytest.fixture(scope="module")
def probe_server() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ProbeHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _pick_task(container: Any) -> dict[str, Any]:
    stmt = (
        sa.select(read_model_tasks)
        .where(read_model_tasks.c.status == "SUCCESS")
        .order_by(read_model_tasks.c.src_updated_at.desc())
        .limit(1)
    )
    with container.console_engine.connect() as conn:
        row = conn.execute(stmt).first()
    assert row is not None
    return dict(row._mapping)


def _job_count(container: Any) -> int:
    with container.console_engine.connect() as conn:
        return int(
            conn.execute(
                sa.select(sa.func.count()).select_from(read_model_jobs)
            ).scalar_one()
        )


def _csv_rows(response: Any) -> list[list[str]]:
    return list(csv.reader(io.StringIO(response.content.decode("utf-8"))))


# ---------------------------------------------------------------------------
# Explorer: cross-job task search
# ---------------------------------------------------------------------------
def test_cross_job_task_search_and_csv(
    viewer: TestClient, demo_container: Any
) -> None:
    response = viewer.get(f"{API}/explorer/tasks", params={"page_size": 5})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["items"]
    assert body["total"] > 0
    assert body["freshness"]["tier"] == "T1"
    assert len(body["items"]) <= 5

    failed = viewer.get(
        f"{API}/explorer/tasks", params={"status": "FAILURE", "page_size": 10}
    )
    assert failed.status_code == 200
    assert failed.json()["items"]
    assert all(item["status"] == "FAILURE" for item in failed.json()["items"])

    task = _pick_task(demo_container)
    found = viewer.get(
        f"{API}/explorer/tasks",
        params={"q": str(task["task_id"]), "window_days": 31},
    )
    assert found.status_code == 200
    assert any(item["task_id"] == task["task_id"] for item in found.json()["items"])

    blocking = viewer.get(
        f"{API}/explorer/tasks",
        params={"only_blocking": "true", "page_size": 10},
    )
    assert blocking.status_code == 200
    for item in blocking.json()["items"]:
        assert (item.get("sev_blocker") or 0) + (item.get("sev_critical") or 0) > 0

    assert viewer.get(
        f"{API}/explorer/tasks", params={"page_size": 101}
    ).status_code == 422
    assert viewer.get(
        f"{API}/explorer/tasks", params={"sort": "not-a-sort"}
    ).status_code == 422

    export = viewer.get(
        f"{API}/explorer/tasks/export.csv", params={"status": "FAILURE"}
    )
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/csv")
    rows = _csv_rows(export)
    assert rows[0][0].lstrip("﻿") == "task_id"
    assert len(rows) > 1


# ---------------------------------------------------------------------------
# Explorer: cross-job violation search
# ---------------------------------------------------------------------------
def test_cross_job_violation_search_and_csv(
    viewer: TestClient, operator: TestClient, demo_container: Any
) -> None:
    operator_response = operator.get(
        f"{API}/explorer/violations", params={"page_size": 10}
    )
    assert operator_response.status_code == 200, operator_response.text
    operator_body = operator_response.json()
    assert operator_body["items"]
    assert operator_body["total"] > 0
    assert operator_body["masked"] is False
    assert operator_body["scanned_jobs"] > 0
    assert any(item.get("sql_line") for item in operator_body["items"])

    rule_code = str(operator_body["items"][0]["rule_code"])
    filtered = operator.get(
        f"{API}/explorer/violations",
        params={"rule_code": rule_code, "page_size": 10},
    )
    assert filtered.status_code == 200
    assert filtered.json()["items"]
    assert all(item["rule_code"] == rule_code for item in filtered.json()["items"])

    text_filtered = operator.get(
        f"{API}/explorer/violations",
        params={"q": rule_code, "page_size": 10},
    )
    assert text_filtered.status_code == 200
    assert text_filtered.json()["items"]

    appealed = operator.get(
        f"{API}/explorer/violations",
        params={"include_appealed": "true", "page_size": 10},
    )
    assert appealed.status_code == 200

    viewer_response = viewer.get(
        f"{API}/explorer/violations", params={"page_size": 10}
    )
    assert viewer_response.status_code == 200
    viewer_body = viewer_response.json()
    assert viewer_body["masked"] is True
    assert viewer_body["items"]
    assert all(
        item["sql_line"] is None and item["support"] is None
        for item in viewer_body["items"]
    )

    viewer_csv = viewer.get(
        f"{API}/explorer/violations/export.csv", params={"rule_code": rule_code}
    )
    assert viewer_csv.status_code == 200
    assert viewer_csv.headers.get("x-ops-masked") == "true"
    viewer_rows = _csv_rows(viewer_csv)
    assert viewer_rows[0][0].lstrip("﻿") == "id"
    assert len(viewer_rows) > 1
    assert all(row[-3] == "" and row[-2] == "" for row in viewer_rows[1:])

    operator_csv = operator.get(
        f"{API}/explorer/violations/export.csv", params={"rule_code": rule_code}
    )
    assert operator_csv.status_code == 200
    assert operator_csv.headers.get("x-ops-masked") is None
    operator_rows = _csv_rows(operator_csv)
    assert any(row[-3] for row in operator_rows[1:])


# ---------------------------------------------------------------------------
# Explorer: curated SQL templates
# ---------------------------------------------------------------------------
def test_sql_templates_execute_on_demo_sqlite(
    viewer: TestClient, viewer_headers: dict[str, str]
) -> None:
    response = viewer.get(f"{API}/explorer/sql/templates")
    assert response.status_code == 200
    body = response.json()
    assert body["dialect"] == "sqlite"
    templates = body["items"]
    assert len(templates) == 12
    assert {item["category"] for item in templates} == {
        "队列排障",
        "租约异常",
        "违规分析",
        "效能与热点",
        "Worker与规则",
    }
    ids = [item["id"] for item in templates]
    assert len(set(ids)) == 12
    assert all(item["title"] and item["description"] and item["sql"] for item in templates)

    for template in templates:
        run = viewer.post(
            f"{API}/explorer/sql/run",
            headers=viewer_headers,
            json={"sql": template["sql"], "max_rows": 5},
        )
        assert run.status_code == 200, (template["id"], run.text)
        payload = run.json()
        assert payload["dialect"] == "sqlite"
        assert payload["columns"]
        assert payload["row_count"] <= 5
        assert payload["duration_ms"] >= 0


# ---------------------------------------------------------------------------
# Explorer: read-only SQL console safety, masking, history
# ---------------------------------------------------------------------------
def test_readonly_sql_console_blocks_writes_and_records_history(
    viewer: TestClient,
    viewer_headers: dict[str, str],
    operator: TestClient,
    operator_headers: dict[str, str],
    demo_container: Any,
) -> None:
    jobs_before = _job_count(demo_container)

    basic = viewer.post(
        f"{API}/explorer/sql/run",
        headers=viewer_headers,
        json={"sql": "SELECT job_id, status FROM linting_jobs ORDER BY job_id LIMIT 3"},
    )
    assert basic.status_code == 200, basic.text
    payload = basic.json()
    assert payload["columns"] == ["job_id", "status"]
    assert payload["row_count"] == 3
    assert payload["truncated"] is False
    assert payload["dialect"] == "sqlite"
    assert payload["masked"] is False

    truncated = viewer.post(
        f"{API}/explorer/sql/run",
        headers=viewer_headers,
        json={
            "sql": "SELECT job_id FROM linting_jobs ORDER BY job_id",
            "max_rows": 2,
        },
    )
    assert truncated.status_code == 200
    assert truncated.json()["row_count"] == 2
    assert truncated.json()["truncated"] is True

    cte = viewer.post(
        f"{API}/explorer/sql/run",
        headers=viewer_headers,
        json={
            "sql": (
                "WITH recent AS (SELECT job_id FROM linting_jobs LIMIT 2) "
                "SELECT job_id FROM recent"
            )
        },
    )
    assert cte.status_code == 200, cte.text
    assert cte.json()["row_count"] == 2

    explained = viewer.post(
        f"{API}/explorer/sql/run",
        headers=viewer_headers,
        json={"sql": "EXPLAIN SELECT 1"},
    )
    assert explained.status_code == 200, explained.text
    assert explained.json()["columns"]

    masked = viewer.post(
        f"{API}/explorer/sql/run",
        headers=viewer_headers,
        json={"sql": "SELECT id, sql_line, support FROM linting_violations LIMIT 5"},
    )
    assert masked.status_code == 200, masked.text
    masked_payload = masked.json()
    assert masked_payload["masked"] is True
    assert all(row["sql_line"] is None and row["support"] is None for row in masked_payload["rows"])

    unmasked = operator.post(
        f"{API}/explorer/sql/run",
        headers=operator_headers,
        json={"sql": "SELECT id, sql_line, support FROM linting_violations LIMIT 5"},
    )
    assert unmasked.status_code == 200, unmasked.text
    assert unmasked.json()["masked"] is False
    assert any(row["sql_line"] for row in unmasked.json()["rows"])

    blocked_statements = (
        "INSERT INTO linting_jobs (job_id) VALUES ('x')",
        "UPDATE linting_tasks SET status = 'SUCCESS'",
        "DELETE FROM linting_tasks",
        "DROP TABLE linting_tasks",
        "TRUNCATE TABLE linting_tasks",
        "CREATE TABLE evil (id INTEGER)",
        "ALTER TABLE linting_tasks ADD COLUMN evil INTEGER",
        "SELECT 1; SELECT 2",
        "SELECT * FROM linting_jobs INTO OUTFILE '/tmp/evil'",
        "PRAGMA table_info(linting_jobs)",
        "/*!50000 DROP TABLE linting_tasks */ SELECT 1",
    )
    for statement in blocked_statements:
        response = viewer.post(
            f"{API}/explorer/sql/run",
            headers=viewer_headers,
            json={"sql": statement},
        )
        assert response.status_code == 422, (statement, response.text)
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    assert _job_count(demo_container) == jobs_before

    too_many_rows = viewer.post(
        f"{API}/explorer/sql/run",
        headers=viewer_headers,
        json={"sql": "SELECT 1", "max_rows": 501},
    )
    assert too_many_rows.status_code == 422

    history = operator.get(
        f"{API}/explorer/sql/history", params={"page_size": 100}
    )
    assert history.status_code == 200
    history_body = history.json()
    assert history_body["total"] > 0
    statuses = {item["status"] for item in history_body["items"]}
    assert "success" in statuses
    assert "blocked" in statuses
    assert any(
        item["sql_text"] and "WITH recent" in item["sql_text"]
        for item in history_body["items"]
    )

    viewer_history = viewer.get(
        f"{API}/explorer/sql/history", params={"page_size": 10}
    )
    assert viewer_history.status_code == 200
    assert viewer_history.json()["masked"] is True
    assert all(item["sql_text"] is None for item in viewer_history.json()["items"])


def test_saved_query_crud(viewer: TestClient, viewer_headers: dict[str, str]) -> None:
    name = f"saved-{uuid.uuid4().hex[:8]}"
    created = viewer.post(
        f"{API}/explorer/sql/saved",
        headers=viewer_headers,
        json={
            "name": name,
            "description": "跨 Job 队列概览",
            "category": "队列排障",
            "sql_text": "SELECT status, COUNT(*) AS n FROM linting_tasks GROUP BY status",
        },
    )
    assert created.status_code == 200, created.text
    query_id = created.json()["item"]["id"]
    assert created.json()["item"]["name"] == name

    duplicate = viewer.post(
        f"{API}/explorer/sql/saved",
        headers=viewer_headers,
        json={"name": name, "sql_text": "SELECT 1"},
    )
    assert duplicate.status_code == 422
    assert duplicate.json()["error"]["code"] == "VALIDATION_ERROR"

    listing = viewer.get(f"{API}/explorer/sql/saved")
    assert listing.status_code == 200
    assert any(item["id"] == query_id for item in listing.json()["items"])

    unsafe = viewer.post(
        f"{API}/explorer/sql/saved",
        headers=viewer_headers,
        json={"name": name + "-bad", "sql_text": "DELETE FROM linting_tasks"},
    )
    assert unsafe.status_code == 422

    deleted = viewer.delete(
        f"{API}/explorer/sql/saved/{query_id}", headers=viewer_headers
    )
    assert deleted.status_code == 200
    assert deleted.json()["ok"] is True
    assert (
        viewer.delete(
            f"{API}/explorer/sql/saved/{query_id}", headers=viewer_headers
        ).status_code
        == 404
    )


# ---------------------------------------------------------------------------
# Plugin registry
# ---------------------------------------------------------------------------
def test_plugin_registry_exposes_all_three_schemas(
    admin: TestClient, viewer: TestClient
) -> None:
    response = admin.get(f"{API}/plugins")
    assert response.status_code == 200, response.text
    plugins = response.json()["items"]
    by_type = {item["plugin_type"]: item for item in plugins}
    assert set(by_type) == {"sqlfluff", "http_generic", "mysql_probe"}
    for item in plugins:
        assert item["display_name"]
        assert item["category"]
        assert item["config_schema"]
        assert any(field["required"] for field in item["config_schema"])
        for field in item["config_schema"]:
            assert field["field_type"] in {
                "text",
                "number",
                "password",
                "boolean",
                "select",
            }
    assert set(by_type["sqlfluff"]["capabilities"]) == {
        "health",
        "queue",
        "jobs",
        "violations",
        "sql_check",
        "integrity",
    }
    assert by_type["mysql_probe"]["config_schema"]
    assert viewer.get(f"{API}/plugins").status_code == 200


# ---------------------------------------------------------------------------
# Service Hub: CRUD, masking, live probe, availability
# ---------------------------------------------------------------------------
def test_service_hub_crud_masking_and_live_probes(
    admin: TestClient,
    admin_headers: dict[str, str],
    demo_container: Any,
    probe_server: str,
) -> None:
    listing = admin.get(f"{API}/services")
    assert listing.status_code == 200, listing.text
    body = listing.json()
    by_name = {item["name"]: item for item in body["items"]}
    assert {
        "SQL核验核心服务",
        "内部统一配置中心",
        "业务只读MySQL主库",
    } <= set(by_name)
    seeded_sqlfluff = by_name["SQL核验核心服务"]
    assert seeded_sqlfluff["plugin_type"] == "sqlfluff"
    assert seeded_sqlfluff["availability_pct"] is not None
    assert 0 <= seeded_sqlfluff["availability_pct"] <= 100
    assert seeded_sqlfluff["probe_count"] >= 200
    assert seeded_sqlfluff["last_status"] in {
        "healthy",
        "warning",
        "unhealthy",
        "unreachable",
    }
    seeded_mysql = by_name["业务只读MySQL主库"]
    assert seeded_mysql["config"]["password"] == "***"
    assert "demo-readonly-pass" not in listing.text
    assert body["summary"]["total"] >= 3

    test_probe = admin.post(
        f"{API}/services/test",
        headers=admin_headers,
        json={"plugin_type": "http_generic", "config": {"base_url": probe_server}},
    )
    assert test_probe.status_code == 200, test_probe.text
    probe_body = test_probe.json()["probe"]
    assert probe_body["status"] == "healthy"
    assert probe_body["latency_ms"] >= 0
    assert probe_body["details"]["http_status"] == 200
    assert test_probe.json()["config"]["base_url"] == probe_server

    bad_config = admin.post(
        f"{API}/services/test",
        headers=admin_headers,
        json={"plugin_type": "sqlfluff", "config": {"base_url": "ftp://nope"}},
    )
    assert bad_config.status_code == 422

    created_ids: list[int] = []
    try:
        name = f"probe-sqlfluff-{uuid.uuid4().hex[:8]}"
        created = admin.post(
            f"{API}/services",
            headers=admin_headers,
            json={
                "name": name,
                "plugin_type": "sqlfluff",
                "description": "本地探针测试",
                "group_name": "测试分组",
                "poll_interval_s": 60,
                "config": {"base_url": probe_server},
            },
        )
        assert created.status_code == 200, created.text
        created_body = created.json()
        service_id = created_body["item"]["id"]
        created_ids.append(service_id)
        assert created_body["probe"]["status"] == "healthy"
        assert created_body["item"]["availability_pct"] == 100.0
        assert created_body["item"]["plugin_display_name"] == "SQL 核验服务"

        history = admin.get(f"{API}/services/{service_id}/history")
        assert history.status_code == 200
        history_body = history.json()
        assert history_body["items"]
        assert len(history_body["sparkline"]) == len(history_body["items"])
        assert history_body["availability_pct"] == 100.0

        probed = admin.post(
            f"{API}/services/{service_id}/probe", headers=admin_headers
        )
        assert probed.status_code == 200
        assert probed.json()["probe"]["status"] == "healthy"

        # Inject a synthetic unreachable snapshot: availability must drop.
        demo_container.repos.services.record_probe(
            service_id,
            status="unreachable",
            latency_ms=0,
            summary="synthetic outage",
            metrics={},
            error="synthetic",
        )
        refreshed = admin.get(f"{API}/services").json()
        refreshed_item = next(
            item for item in refreshed["items"] if item["id"] == service_id
        )
        assert refreshed_item["availability_pct"] is not None
        assert refreshed_item["availability_pct"] < 100.0

        mysql_name = f"probe-mysql-{uuid.uuid4().hex[:8]}"
        mysql_created = admin.post(
            f"{API}/services",
            headers=admin_headers,
            json={
                "name": mysql_name,
                "plugin_type": "mysql_probe",
                "config": {
                    "host": "127.0.0.1",
                    "port": 1,
                    "username": "ops_ro",
                    "password": "SuperSecret#123",
                    "database": "sqlfluff",
                },
            },
        )
        assert mysql_created.status_code == 200, mysql_created.text
        mysql_body = mysql_created.json()
        mysql_id = mysql_body["item"]["id"]
        created_ids.append(mysql_id)
        assert mysql_body["probe"]["status"] == "unreachable"
        assert mysql_body["item"]["config"]["password"] == "***"
        assert "SuperSecret#123" not in mysql_created.text
        stored = demo_container.repos.services.get(mysql_id)
        assert stored is not None and "SuperSecret#123" in stored["config_json"]

        patched = admin.patch(
            f"{API}/services/{mysql_id}",
            headers=admin_headers,
            json={
                "description": "更新后的描述",
                "config": {
                    "host": "127.0.0.1",
                    "port": 1,
                    "username": "ops_ro",
                    "password": "",
                    "database": "sqlfluff",
                },
            },
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["item"]["description"] == "更新后的描述"
        assert patched.json()["item"]["config"]["password"] == "***"
        assert "SuperSecret#123" not in patched.text
        stored_after = demo_container.repos.services.get(mysql_id)
        assert stored_after is not None
        assert "SuperSecret#123" in stored_after["config_json"]

        all_probe = admin.post(f"{API}/services/probe-all", headers=admin_headers)
        assert all_probe.status_code == 200
        all_body = all_probe.json()
        assert all_body["checked"] >= 3
        assert sum(all_body["by_status"].values()) == all_body["checked"]

        masked_listing = admin.get(f"{API}/services")
        assert "SuperSecret#123" not in masked_listing.text
    finally:
        for service_id in created_ids:
            deleted = admin.delete(
                f"{API}/services/{service_id}", headers=admin_headers
            )
            assert deleted.status_code == 200

    assert admin.get(f"{API}/services/{created_ids[0]}/history").status_code == 404


# ---------------------------------------------------------------------------
# Instances: check-all
# ---------------------------------------------------------------------------
def test_instances_check_all(
    operator: TestClient,
    operator_headers: dict[str, str],
    viewer: TestClient,
    viewer_headers: dict[str, str],
) -> None:
    forbidden = viewer.post(f"{API}/instances/check-all", headers=viewer_headers)
    assert forbidden.status_code == 403

    response = operator.post(f"{API}/instances/check-all", headers=operator_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["checked"] >= 4
    assert len(body["items"]) == body["checked"]
    assert sum(body["by_status"].values()) == body["checked"]
    assert body["as_of"].endswith("Z")
    for item in body["items"]:
        assert item["overall_status"] in {
            "healthy",
            "warning",
            "unhealthy",
            "unreachable",
        }
