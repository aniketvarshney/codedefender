import os

from app.core.config import settings


def validate_startup_configuration() -> None:
    """
    Validate required configuration when running in production.

    Local development and tests are not subject to these checks.
    Set APP_ENV=production in the production environment.
    """

    environment = os.getenv(
        "APP_ENV",
        "development",
    ).strip().lower()

    if environment not in {"production", "prod"}:
        return

    required_settings = {
        "DATABASE_URL": getattr(
            settings, "database_url", None
        ),
        "GROQ_API_KEY": getattr(
            settings, "groq_api_key", None
        ),
        "AUTH_SECRET_KEY": getattr(
            settings, "auth_secret_key", None
        ),
    }

    missing = [
        name
        for name, value in required_settings.items()
        if not isinstance(value, str) or not value.strip()
    ]

    if missing:
        raise RuntimeError(
            "Missing required production settings: "
            + ", ".join(missing)
        )

    secret_key = settings.auth_secret_key

    if len(secret_key) < 32:
        raise RuntimeError(
            "AUTH_SECRET_KEY must contain at least "
            "32 characters in production."
        )

    if secret_key.lower() in {
        "change-me",
        "replace-me",
        "secret",
        "your-secret-key",
    }:
        raise RuntimeError(
            "AUTH_SECRET_KEY must be changed from its placeholder value."
        )