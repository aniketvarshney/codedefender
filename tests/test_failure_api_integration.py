import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.exception_handlers import (
    register_exception_handlers,
)
from app.middleware.request_logging import (
    RequestLoggingMiddleware,
)
from app.services.question_generator import (
    LLMConfigurationError,
    LLMServiceError,
)
from app.services.repository_analyzer import (
    RepositoryFetchError,
)


@pytest.fixture
def failure_client():
    app = FastAPI()

    # Add request IDs and HTTP request logging.
    app.add_middleware(RequestLoggingMiddleware)

    # Register the same handlers used by CodeDefender.
    register_exception_handlers(app)

    @app.get("/test/llm-failure")
    async def llm_failure():
        raise LLMServiceError(
            "Internal provider details must not be exposed."
        )

    @app.get("/test/llm-configuration")
    async def llm_configuration_failure():
        raise LLMConfigurationError(
            "Internal configuration details."
        )

    @app.get("/test/github-not-found")
    async def github_not_found():
        raise RepositoryFetchError(
            404,
            "Repository was not found.",
        )

    @app.get("/test/github-rate-limit")
    async def github_rate_limit():
        raise RepositoryFetchError(
            429,
            "GitHub API rate limit reached. Try again later.",
        )

    @app.get("/test/unexpected-failure")
    async def unexpected_failure():
        raise RuntimeError(
            "Sensitive internal exception details."
        )

    return TestClient(
        app,
        raise_server_exceptions=False,
    )


@pytest.mark.parametrize(
    ("path", "expected_status", "expected_detail"),
    [
        (
            "/test/llm-failure",
            502,
            "The AI service could not complete the request.",
        ),
        (
            "/test/llm-configuration",
            503,
            "The AI service is not configured correctly.",
        ),
        (
            "/test/github-not-found",
            404,
            "Repository was not found.",
        ),
        (
            "/test/github-rate-limit",
            429,
            "GitHub API rate limit reached. Try again later.",
        ),
        (
            "/test/unexpected-failure",
            500,
            "An unexpected server error occurred.",
        ),
    ],
)
def test_failure_responses_are_sanitized(
    failure_client,
    path,
    expected_status,
    expected_detail,
):
    response = failure_client.get(path)

    assert response.status_code == expected_status

    body = response.json()

    assert body["detail"] == expected_detail

    # Request IDs should be available in the body and header.
    assert body["request_id"]
    assert (
        response.headers["X-Request-ID"]
        == body["request_id"]
    )


def test_unexpected_error_does_not_expose_internal_details(
    failure_client,
):
    response = failure_client.get(
        "/test/unexpected-failure"
    )

    assert response.status_code == 500

    assert (
        "Sensitive internal exception details."
        not in response.text
    )


def test_each_failure_gets_a_unique_request_id(
    failure_client,
):
    first_response = failure_client.get(
        "/test/llm-failure"
    )

    second_response = failure_client.get(
        "/test/llm-failure"
    )

    first_id = first_response.headers["X-Request-ID"]
    second_id = second_response.headers["X-Request-ID"]

    assert first_id
    assert second_id
    assert first_id != second_id