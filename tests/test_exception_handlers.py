import asyncio
import json

from sqlalchemy.exc import SQLAlchemyError
from starlette.requests import Request

from app.core.exception_handlers import (
    database_error_handler,
    unexpected_exception_handler,
)

import asyncio

import pytest

from app.core.exception_handlers import (
    repository_error_handler,
    ai_service_error_handler,
    ai_configuration_error_handler,
)
from app.services.repository_analyzer import RepositoryFetchError
from app.services.question_generator import (
    LLMConfigurationError,
    LLMServiceError,
)


def make_request() -> Request:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/test",
        "raw_path": b"/test",
        "query_string": b"",
        "headers": [],
        "client": ("testclient", 1234),
        "server": ("testserver", 80),
    }

    request = Request(scope)
    request.state.request_id = "test-request-123"

    return request


def test_unexpected_error_is_sanitized():
    request = make_request()

    response = asyncio.run(
        unexpected_exception_handler(
            request,
            RuntimeError("internal private detail"),
        )
    )

    body = json.loads(response.body)

    assert response.status_code == 500
    assert body["detail"] == (
        "An unexpected server error occurred."
    )
    assert body["request_id"] == "test-request-123"
    assert (
        response.headers["X-Request-ID"]
        == "test-request-123"
    )

    # Internal exception details must not reach the client.
    assert "internal private detail" not in response.body.decode()


def test_database_error_does_not_expose_internal_details():
    request = make_request()

    response = asyncio.run(
        database_error_handler(
            request,
            SQLAlchemyError("sensitive database detail"),
        )
    )

    body = json.loads(response.body)

    assert response.status_code == 500
    assert body["detail"] == "A database operation failed."
    assert body["request_id"] == "test-request-123"

    assert (
        "sensitive database detail"
        not in response.body.decode()
    )

@pytest.mark.parametrize(
    ("status_code", "detail"),
    [
        (404, "Repository was not found."),
        (422, "No eligible Python source files were found."),
        (429, "GitHub API rate limit reached. Try again later."),
        (502, "Unable to connect to GitHub after retries."),
        (504, "GitHub request timed out after retries."),
    ],
)
def test_repository_handler_preserves_safe_error(
    status_code: int,
    detail: str,
):
    request = make_request()
    exc = RepositoryFetchError(status_code, detail)

    response = asyncio.run(
        repository_error_handler(request, exc)
    )

    import json

    body = json.loads(response.body)

    assert response.status_code == status_code
    assert body["detail"] == detail
    assert body["request_id"] == "test-request-123"
    assert (
        response.headers["X-Request-ID"]
        == "test-request-123"
    )


def test_llm_service_handler_hides_internal_error():
    request = make_request()

    response = asyncio.run(
        ai_service_error_handler(
            request,
            LLMServiceError(
                "Internal provider response with sensitive details"
            ),
        )
    )

    import json

    body = json.loads(response.body)

    assert response.status_code == 502
    assert body["detail"] == (
        "The AI service could not complete the request."
    )
    assert body["request_id"] == "test-request-123"
    assert "sensitive details" not in response.body.decode()


def test_llm_configuration_handler_returns_503():
    request = make_request()

    response = asyncio.run(
        ai_configuration_error_handler(
            request,
            LLMConfigurationError(
                "Configuration details should stay internal"
            ),
        )
    )

    import json

    body = json.loads(response.body)

    assert response.status_code == 503
    assert body["detail"] == (
        "The AI service is not configured correctly."
    )
    assert "Configuration details" not in response.body.decode()