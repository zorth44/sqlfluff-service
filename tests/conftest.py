"""Pytest fixtures: demo app with authenticated viewer/operator/admin clients."""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
for candidate in (BACKEND, Path(__file__).resolve().parent):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from app.config import Settings  # noqa: E402
from app.domain.enums import Role  # noqa: E402
from app.main import create_app  # noqa: E402

API = "/ops-api/v1"

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "demo-admin-12345"
VIEWER_USERNAME = "viewer"
VIEWER_PASSWORD = "viewer-pass-12345"
OPERATOR_USERNAME = "operator"
OPERATOR_PASSWORD = "operator-pass-12345"


def login(client: TestClient, username: str, password: str) -> dict[str, str]:
    response = client.post(
        f"{API}/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    token = client.cookies.get("ops_csrf")
    assert token
    return {"X-Ops-CSRF": token}


def _ensure_user(container: Any, username: str, password: str, role: Role) -> None:
    if container.repos.users.get_by_username(username) is not None:
        return
    container.auth_service.create_user(
        username,
        password,
        role=role,
        display_name=username.title(),
        must_change_password=False,
    )


@pytest.fixture(scope="session")
def demo_settings() -> Settings:
    data_dir = Path(tempfile.mkdtemp(prefix="ops-console-tests-"))
    return Settings(
        demo_mode=True,
        demo_seed="42",
        demo_reset_on_start=True,
        demo_latency_ms=0,
        data_dir=data_dir,
        static_dir=data_dir / "static",
        cookie_secure=False,
        auth_mode="local",
        bootstrap_admin_user=ADMIN_USERNAME,
        bootstrap_admin_password=ADMIN_PASSWORD,
        log_level="WARNING",
    )


@pytest.fixture(scope="session")
def demo_client(demo_settings: Settings) -> Iterator[TestClient]:
    app = create_app(demo_settings)
    with TestClient(app) as client:
        container = client.app.state.container
        _ensure_user(container, VIEWER_USERNAME, VIEWER_PASSWORD, Role.VIEWER)
        _ensure_user(container, OPERATOR_USERNAME, OPERATOR_PASSWORD, Role.OPERATOR)
        yield client


@pytest.fixture(scope="session")
def demo_container(demo_client: TestClient) -> Any:
    return demo_client.app.state.container


@pytest.fixture
def viewer(demo_client: TestClient) -> TestClient:
    client = TestClient(demo_client.app)
    login(client, VIEWER_USERNAME, VIEWER_PASSWORD)
    return client


@pytest.fixture
def viewer_headers(viewer: TestClient) -> dict[str, str]:
    token = viewer.cookies.get("ops_csrf")
    assert token
    return {"X-Ops-CSRF": token}


@pytest.fixture
def operator(demo_client: TestClient) -> TestClient:
    client = TestClient(demo_client.app)
    login(client, OPERATOR_USERNAME, OPERATOR_PASSWORD)
    return client


@pytest.fixture
def operator_headers(operator: TestClient) -> dict[str, str]:
    token = operator.cookies.get("ops_csrf")
    assert token
    return {"X-Ops-CSRF": token}


@pytest.fixture
def admin(demo_client: TestClient) -> TestClient:
    client = TestClient(demo_client.app)
    login(client, ADMIN_USERNAME, ADMIN_PASSWORD)
    return client


@pytest.fixture
def admin_headers(admin: TestClient) -> dict[str, str]:
    token = admin.cookies.get("ops_csrf")
    assert token
    return {"X-Ops-CSRF": token}


@pytest.fixture
def degraded_client(tmp_path: Path) -> Iterator[TestClient]:
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html><body>ops spa</body></html>", encoding="utf-8")
    (static / "assets" / "app.js").write_text("console.log('ops');", encoding="utf-8")
    settings = Settings(
        demo_mode=False,
        data_dir=tmp_path / "data",
        static_dir=static,
        cookie_secure=False,
        auth_mode="local",
        bootstrap_admin_user="admin",
        bootstrap_admin_password="degraded-admin-12345",
        log_level="WARNING",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        login(client, "admin", "degraded-admin-12345")
        yield client
