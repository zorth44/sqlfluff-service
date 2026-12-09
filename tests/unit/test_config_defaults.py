"""Frictionless offline defaults and explicit auth-mode behaviour."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.domain.enums import AuthMode


def test_auth_and_cookie_defaults_are_offline_friendly() -> None:
    assert Settings.model_fields["auth_mode"].default is AuthMode.NONE
    assert Settings.model_fields["cookie_secure"].default is False


def test_none_mode_boots_without_allow_insecure() -> None:
    settings = Settings(_env_file=None, auth_mode="none", allow_insecure=False)
    assert settings.auth_mode is AuthMode.NONE
    assert settings.cookie_secure is False


def test_local_and_proxy_modes_still_work_when_explicitly_configured() -> None:
    local = Settings(_env_file=None, auth_mode="local")
    assert local.auth_mode is AuthMode.LOCAL

    proxy = Settings(
        _env_file=None,
        auth_mode="proxy",
        proxy_trusted_cidrs="10.0.0.0/8",
    )
    assert proxy.auth_mode is AuthMode.PROXY


def test_proxy_mode_still_requires_trusted_cidrs() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, auth_mode="proxy", proxy_trusted_cidrs="")
