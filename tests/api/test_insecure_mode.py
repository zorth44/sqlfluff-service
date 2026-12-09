"""Zero-login ``auth_mode=none`` mode: no warning, no CSRF friction."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import API  # type: ignore[import-not-found]
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def insecure_client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        _env_file=None,
        demo_mode=False,
        data_dir=tmp_path / "data",
        static_dir=tmp_path / "static",
        auth_mode="none",
        allow_insecure=False,
        cookie_secure=False,
        service_database_url=None,
        mysql_database_host=None,
        log_level="WARNING",
    )
    with TestClient(create_app(settings)) as client:
        yield client


def test_none_mode_session_has_no_warning(insecure_client: TestClient) -> None:
    session = insecure_client.get(f"{API}/auth/session")
    assert session.status_code == 200
    body = session.json()
    assert body["auth_mode"] == "none"
    assert body["warning"] is None
    assert body["user"]["role"] == "admin"


def test_none_mode_meta_reports_source_flags(insecure_client: TestClient) -> None:
    meta = insecure_client.get(f"{API}/meta")
    assert meta.status_code == 200
    body = meta.json()
    assert body["auth_mode"] == "none"
    assert body["demo_mode"] is False
    assert body["mutations_enabled"] is True
    assert body["source_configured"] is False
    assert body["source_available"] is False


def test_none_mode_mutations_skip_csrf(insecure_client: TestClient) -> None:
    created = insecure_client.post(
        f"{API}/views",
        json={"module": "jobs", "name": "insecure-view", "query": {}},
    )
    assert created.status_code == 200, created.text
    view_id = created.json()["id"]
    deleted = insecure_client.delete(f"{API}/views/{view_id}")
    assert deleted.status_code == 200
