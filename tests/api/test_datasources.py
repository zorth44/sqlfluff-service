"""Dynamic datasource management: URL building, live tests and hot reload."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from conftest import ADMIN_PASSWORD, ADMIN_USERNAME, API, login  # type: ignore[import-not-found]
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.datasource_service import (
    ENV_DATASOURCE_NAME,
    build_datasource_url,
    datasource_public,
    masked_datasource_url,
)
from app.source.engine import create_writable_sqlite_engine
from app.source.schema import create_source_schema, linting_jobs
from app.store import (
    EXPECTED_TABLE_COUNT,
    SCHEMA_VERSION,
    Repos,
    create_console_engine,
    get_schema_version,
    init_console_store,
)


def _settings(data_dir: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "demo_mode": False,
        "demo_seed": "false",
        "console_database_url": None,
        "service_database_url": None,
        "mysql_database_host": None,
        "mysql_database_port": 3306,
        "mysql_database_username": None,
        "mysql_database_password": None,
        "mysql_database_name": None,
        "data_dir": data_dir,
        "static_dir": data_dir / "static",
        "cookie_secure": False,
        "auth_mode": "local",
        "allow_insecure": False,
        "bootstrap_admin_user": ADMIN_USERNAME,
        "bootstrap_admin_password": ADMIN_PASSWORD,
        "log_level": "WARNING",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def _make_source_db(path: Path, *, jobs: int = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_writable_sqlite_engine(f"sqlite:///{path}")
    try:
        create_source_schema(engine)
        with engine.begin() as conn:
            for index in range(jobs):
                conn.execute(
                    sa.insert(linting_jobs).values(
                        job_id=f"job-{index}",
                        status="COMPLETED",
                        submission_type="SINGLE_FILE",
                        source_path=f"/tmp/file-{index}.sql",
                        dialect="hive",
                        user_id="user-1",
                        product_name="product-1",
                        created_at=datetime(2026, 1, 1, 10, 0, 0),
                        updated_at=datetime(2026, 1, 1, 10, 0, 5),
                    )
                )
    finally:
        engine.dispose()


@pytest.fixture()
def ds_client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(_settings(tmp_path / "data"))
    with TestClient(app) as client:
        client.headers.update(login(client, ADMIN_USERNAME, ADMIN_PASSWORD))
        yield client


def _container(client: TestClient) -> Any:
    return client.app.state.container


# ---------------------------------------------------------------------------
# URL building / masking
# ---------------------------------------------------------------------------
def test_structured_password_is_quoted_and_never_exposed() -> None:
    row: dict[str, Any] = {
        "id": 1,
        "name": "prod",
        "db_type": "mysql",
        "host": "10.1.2.3",
        "port": 3307,
        "username": "ops",
        "password": "Boc@2023!!",
        "database_name": "sqlfluff",
        "is_active": 1,
    }
    url = build_datasource_url(row)
    assert url == (
        "mysql+pymysql://ops:Boc%402023%21%21@10.1.2.3:3307/"
        "sqlfluff?charset=utf8mb4"
    )
    public = datasource_public(row)
    serialized = json.dumps(public, ensure_ascii=False)
    assert "Boc" not in serialized
    assert "Boc%40" not in serialized
    assert public["has_password"] is True
    assert "***" in str(public["masked_url"])
    assert "Boc" not in str(masked_datasource_url(row))


def test_raw_url_is_normalized_to_pymysql_with_charset() -> None:
    url = build_datasource_url(
        {"db_type": "mysql", "raw_url": "mysql://ops:secret@db.intra:3306/sqlfluff"}
    )
    assert url.startswith("mysql+pymysql://ops:secret@db.intra:3306/sqlfluff")
    assert "charset=utf8mb4" in url


def test_sqlite_raw_url_is_not_mistaken_for_mysql() -> None:
    url = build_datasource_url(
        {"db_type": "sqlite", "raw_url": "sqlite:////data/mysql/sqlfluff.db"}
    )
    assert url == "sqlite:////data/mysql/sqlfluff.db"


def test_sqlite_requires_a_database_path() -> None:
    with pytest.raises(ValueError):
        build_datasource_url({"db_type": "sqlite"})


# ---------------------------------------------------------------------------
# Live connection test
# ---------------------------------------------------------------------------
def test_test_connection_sqlite_reports_tables(ds_client: TestClient, tmp_path: Path) -> None:
    source = tmp_path / "source.db"
    _make_source_db(source, jobs=3)

    response = ds_client.post(
        f"{API}/datasources/test",
        json={"db_type": "sqlite", "database_name": str(source)},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["dialect"] == "sqlite"
    assert body["server_version"]
    assert body["duration_ms"] >= 0
    assert body["missing_tables"] == []
    assert body["schema_ready"] is True
    assert body["tables"]["linting_jobs"] == 3
    assert body["tables"]["linting_tasks"] == 0
    assert body["tables"]["worker_registry"] == 0
    assert "password" not in json.dumps(body)

    empty = tmp_path / "empty.db"
    empty_response = ds_client.post(
        f"{API}/datasources/test",
        json={"db_type": "sqlite", "database_name": str(empty)},
    )
    assert empty_response.status_code == 200
    empty_body = empty_response.json()
    assert empty_body["ok"] is True
    assert empty_body["schema_ready"] is False
    assert set(empty_body["missing_tables"]) == {
        "linting_jobs",
        "linting_tasks",
        "linting_violations",
        "rule_definitions",
        "worker_registry",
    }
    assert all(value is None for value in empty_body["tables"].values())


def test_saved_datasource_test_reuses_password_without_leaking(
    ds_client: TestClient,
) -> None:
    created = ds_client.post(
        f"{API}/datasources",
        json={
            "name": "saved-mysql",
            "db_type": "mysql",
            "host": "127.0.0.1",
            "port": 1,
            "username": "ops",
            "password": "Boc@2023!!",
            "database_name": "sqlfluff",
            "activate": False,
        },
    )
    assert created.status_code == 200, created.text
    datasource_id = created.json()["item"]["id"]

    response = ds_client.post(
        f"{API}/datasources/test",
        json={"datasource_id": datasource_id, "port": 2},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["datasource_id"] == datasource_id
    assert "Boc" not in response.text
    assert "Boc" not in str(body.get("error"))

    row = _container(ds_client).repos.datasources.get(datasource_id)
    assert row is not None
    assert row["password"] == "Boc@2023!!"
    assert row["last_status"] == "error"
    assert row["last_tested_at"]


# ---------------------------------------------------------------------------
# Create / activate / hot reload / clear
# ---------------------------------------------------------------------------
def test_create_activate_hot_reload_and_clear(
    ds_client: TestClient, tmp_path: Path
) -> None:
    container = _container(ds_client)
    first_db = tmp_path / "first.db"
    second_db = tmp_path / "second.db"
    _make_source_db(first_db, jobs=2)
    _make_source_db(second_db, jobs=5)

    first = ds_client.post(
        f"{API}/datasources",
        json={
            "name": "first",
            "db_type": "sqlite",
            "database_name": str(first_db),
            "activate": True,
        },
    )
    assert first.status_code == 200, first.text
    first_body = first.json()
    first_id = first_body["item"]["id"]
    assert first_body["active_status"]["available"] is True
    assert first_body["active_status"]["active_id"] == first_id
    assert first_body["item"]["is_active"] is True
    assert container.source_repo is not None
    assert container.source_datasource_id == first_id

    tick = container.poller.tick()
    assert tick["error"] is None, tick
    assert container.repos.read_model.list_jobs()[1] >= 1
    container.repos.operations.set_state("switch_marker", "present")

    second = ds_client.post(
        f"{API}/datasources",
        json={
            "name": "second",
            "db_type": "sqlite",
            "database_name": str(second_db),
            "activate": True,
        },
    )
    assert second.status_code == 200, second.text
    second_body = second.json()
    second_id = second_body["item"]["id"]
    assert second_id != first_id
    assert second_body["active_status"]["active_id"] == second_id
    assert second_body["active_status"]["available"] is True
    cleared = second_body["reload"]["cleared"]
    assert cleared["sync_state"] >= 1
    assert cleared["read_model_jobs"] >= 1
    assert container.repos.operations.get_state("switch_marker") is None
    assert container.source_datasource_id == second_id

    listing = ds_client.get(f"{API}/datasources")
    assert listing.status_code == 200
    listing_body = listing.json()
    assert listing_body["active_status"]["active_id"] == second_id
    assert len(listing_body["items"]) == 2
    assert "Boc" not in listing.text
    names = {item["name"]: item for item in listing_body["items"]}
    assert names["first"]["is_active"] is False
    assert names["second"]["is_active"] is True


def test_patch_blank_password_keeps_existing_and_reloads_active(
    ds_client: TestClient,
) -> None:
    container = _container(ds_client)
    created = ds_client.post(
        f"{API}/datasources",
        json={
            "name": "patch-me",
            "db_type": "mysql",
            "host": "127.0.0.1",
            "port": 1,
            "username": "ops",
            "password": "Boc@2023!!",
            "database_name": "sqlfluff",
            "activate": False,
        },
    )
    assert created.status_code == 200, created.text
    datasource_id = created.json()["item"]["id"]

    patched = ds_client.patch(
        f"{API}/datasources/{datasource_id}",
        json={"host": "127.0.0.1", "port": 2, "password": ""},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["item"]["port"] == 2
    row = container.repos.datasources.get(datasource_id)
    assert row is not None and row["password"] == "Boc@2023!!"

    activated = ds_client.post(f"{API}/datasources/{datasource_id}/activate")
    assert activated.status_code == 200, activated.text
    body = activated.json()
    assert body["active_status"]["active_id"] == datasource_id
    assert body["active_status"]["configured"] is True
    assert body["active_status"]["available"] is False
    assert body["reload"]["reloaded"] is True
    assert container.source_repo is not None
    assert container.source_available is False
    assert container.source_error
    assert "Boc" not in activated.text

    patched_active = ds_client.patch(
        f"{API}/datasources/{datasource_id}",
        json={"database_name": "sqlfluff_v2"},
    )
    assert patched_active.status_code == 200, patched_active.text
    assert patched_active.json()["reload"] is not None
    assert "Boc" not in patched_active.text


def test_delete_active_datasource_clears_source(ds_client: TestClient, tmp_path: Path) -> None:
    container = _container(ds_client)
    source = tmp_path / "active.db"
    _make_source_db(source, jobs=1)
    created = ds_client.post(
        f"{API}/datasources",
        json={
            "name": "to-delete",
            "db_type": "sqlite",
            "database_name": str(source),
            "activate": True,
        },
    )
    assert created.status_code == 200, created.text
    datasource_id = created.json()["item"]["id"]
    assert container.source_repo is not None

    deleted = ds_client.delete(f"{API}/datasources/{datasource_id}")
    assert deleted.status_code == 200, deleted.text
    body = deleted.json()
    assert body["ok"] is True
    assert body["active_status"]["active_id"] is None
    assert body["active_status"]["configured"] is False
    assert container.source_repo is None
    assert container.source_engine is None
    assert container.source_available is False


# ---------------------------------------------------------------------------
# Startup behaviour
# ---------------------------------------------------------------------------
def test_startup_seeds_env_datasource_and_restart_reuses_it(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    source = tmp_path / "service.db"
    _make_source_db(source, jobs=4)
    service_url = f"sqlite:///{source}"

    first_settings = _settings(
        data_dir,
        auth_mode="none",
        service_database_url=service_url,
    )
    with TestClient(create_app(first_settings)) as client:
        container = client.app.state.container
        active = container.repos.datasources.get_active()
        assert active is not None
        assert active["name"] == ENV_DATASOURCE_NAME
        assert container.source_repo is not None
        assert container.source_available is True
        assert container.source_datasource_id == active["id"]
        meta = client.get(f"{API}/meta").json()
        assert meta["auth_mode"] == "none"
        assert meta["source_configured"] is True
        assert meta["source_available"] is True

    # Second boot without any env source must reuse the persisted active row.
    second_settings = _settings(data_dir, auth_mode="none")
    with TestClient(create_app(second_settings)) as client:
        container = client.app.state.container
        active = container.repos.datasources.get_active()
        assert active is not None
        assert container.source_repo is not None
        assert container.source_available is True
        assert container.source_datasource_id == active["id"]


def test_startup_without_source_boots_cleanly(tmp_path: Path) -> None:
    settings = _settings(tmp_path / "data", auth_mode="none")
    with TestClient(create_app(settings)) as client:
        container = client.app.state.container
        assert container.repos.datasources.get_active() is None
        assert container.source_repo is None
        assert container.source_available is False
        meta = client.get(f"{API}/meta").json()
        assert meta["source_configured"] is False
        assert meta["source_available"] is False
        assert client.get(f"{API}/jobs").status_code == 200


# ---------------------------------------------------------------------------
# Console schema upgrade
# ---------------------------------------------------------------------------
def test_init_console_store_adds_datasources_to_existing_db(tmp_path: Path) -> None:
    engine = create_console_engine(f"sqlite:///{tmp_path / 'console.db'}")
    try:
        init_console_store(engine)
        assert get_schema_version(engine) == SCHEMA_VERSION
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE datasources")
        init_console_store(engine)
        tables = set(sa.inspect(engine).get_table_names())
        assert "datasources" in tables
        assert len(tables) == EXPECTED_TABLE_COUNT
        assert get_schema_version(engine) == SCHEMA_VERSION
        # Re-running on a fully current DB stays idempotent.
        init_console_store(engine)
        repos = Repos.from_engine(engine)
        assert repos.datasources.list_all() == []
    finally:
        engine.dispose()
