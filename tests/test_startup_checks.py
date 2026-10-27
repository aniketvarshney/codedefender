from types import SimpleNamespace

import pytest

from app.core import startup_checks


def test_development_does_not_require_production_settings(
    monkeypatch,
):
    monkeypatch.setenv("APP_ENV", "development")

    monkeypatch.setattr(
        startup_checks,
        "settings",
        SimpleNamespace(
            database_url=None,
            groq_api_key=None,
            auth_secret_key=None,
        ),
    )

    # Should not raise in development.
    startup_checks.validate_startup_configuration()


def test_production_rejects_missing_required_settings(
    monkeypatch,
):
    monkeypatch.setenv("APP_ENV", "production")

    monkeypatch.setattr(
        startup_checks,
        "settings",
        SimpleNamespace(
            database_url="",
            groq_api_key=None,
            auth_secret_key="a" * 40,
        ),
    )

    with pytest.raises(
        RuntimeError,
        match="Missing required production settings",
    ):
        startup_checks.validate_startup_configuration()


def test_production_rejects_short_auth_secret(
    monkeypatch,
):
    monkeypatch.setenv("APP_ENV", "production")

    monkeypatch.setattr(
        startup_checks,
        "settings",
        SimpleNamespace(
            database_url="postgresql://example/db",
            groq_api_key="test-only-key",
            auth_secret_key="too-short",
        ),
    )

    with pytest.raises(
        RuntimeError,
        match="AUTH_SECRET_KEY must contain at least 32 characters",
    ):
        startup_checks.validate_startup_configuration()


def test_production_accepts_valid_required_settings(
    monkeypatch,
):
    monkeypatch.setenv("APP_ENV", "production")

    monkeypatch.setattr(
        startup_checks,
        "settings",
        SimpleNamespace(
            database_url="postgresql://example/db",
            groq_api_key="test-only-key",
            auth_secret_key="a" * 40,
        ),
    )

    # Should not raise.
    startup_checks.validate_startup_configuration()