import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.services.repository_analyzer import (
    RepositoryFetchError,
    _get_json,
)


def make_response(
    status_code: int,
    json_data: dict,
    url: str,
    headers: dict | None = None,
) -> httpx.Response:
    request = httpx.Request("GET", url)

    return httpx.Response(
        status_code,
        json=json_data,
        headers=headers,
        request=request,
    )


# ---------------------------------------------------------
# Existing retry tests
# ---------------------------------------------------------


def test_github_retries_temporary_http_error():
    async def run_test():
        url = "https://api.github.com/repos/example/project"

        client = AsyncMock()
        client.get = AsyncMock(
            side_effect=[
                make_response(
                    503, {"message": "unavailable"}, url
                ),
                make_response(200, {"name": "project"}, url),
            ]
        )

        with patch(
            "app.services.repository_analyzer.asyncio.sleep",
            new_callable=AsyncMock,
        ) as mock_sleep:
            result = await _get_json(client, url)

        assert result == {"name": "project"}
        assert client.get.await_count == 2
        assert mock_sleep.await_count == 1

    asyncio.run(run_test())


def test_github_retries_timeout():
    async def run_test():
        url = "https://api.github.com/repos/example/project"

        client = AsyncMock()
        client.get = AsyncMock(
            side_effect=[
                httpx.TimeoutException("Temporary timeout"),
                make_response(200, {"name": "project"}, url),
            ]
        )

        with patch(
            "app.services.repository_analyzer.asyncio.sleep",
            new_callable=AsyncMock,
        ) as mock_sleep:
            result = await _get_json(client, url)

        assert result == {"name": "project"}
        assert client.get.await_count == 2
        assert mock_sleep.await_count == 1

    asyncio.run(run_test())


def test_github_does_not_retry_not_found():
    async def run_test():
        url = "https://api.github.com/repos/example/missing"

        client = AsyncMock()
        client.get = AsyncMock(
            return_value=make_response(
                404, {"message": "Not Found"}, url
            )
        )

        with patch(
            "app.services.repository_analyzer.asyncio.sleep",
            new_callable=AsyncMock,
        ) as mock_sleep:
            with pytest.raises(RepositoryFetchError) as exc_info:
                await _get_json(client, url)

        assert exc_info.value.status_code == 404
        assert client.get.await_count == 1
        assert mock_sleep.await_count == 0

    asyncio.run(run_test())


def test_github_timeout_after_retries_returns_504():
    async def run_test():
        url = "https://api.github.com/repos/example/project"

        client = AsyncMock()
        client.get = AsyncMock(
            side_effect=[
                httpx.TimeoutException("Timeout 1"),
                httpx.TimeoutException("Timeout 2"),
                httpx.TimeoutException("Timeout 3"),
            ]
        )

        with patch(
            "app.services.repository_analyzer.asyncio.sleep",
            new_callable=AsyncMock,
        ) as mock_sleep:
            with pytest.raises(RepositoryFetchError) as exc_info:
                await _get_json(client, url)

        assert exc_info.value.status_code == 504
        assert client.get.await_count == 3
        assert mock_sleep.await_count == 2

    asyncio.run(run_test())


# ---------------------------------------------------------
# HTTP access and rate-limit failures
# ---------------------------------------------------------


@pytest.mark.parametrize(
    ("status_code", "headers", "expected_code"),
    [
        (403, {}, 403),
        (403, {"X-RateLimit-Remaining": "0"}, 429),
        (429, {}, 429),
    ],
)
def test_github_access_and_rate_limit_errors_are_not_retried(
    status_code,
    headers,
    expected_code,
):
    async def run_test():
        url = "https://api.github.com/repos/example/project"

        response = make_response(
            status_code,
            {"message": "Request denied"},
            url,
            headers=headers,
        )

        client = AsyncMock()
        client.get = AsyncMock(return_value=response)

        with patch(
            "app.services.repository_analyzer.asyncio.sleep",
            new_callable=AsyncMock,
        ) as mock_sleep:
            with pytest.raises(RepositoryFetchError) as exc_info:
                await _get_json(client, url)

        assert exc_info.value.status_code == expected_code
        assert client.get.await_count == 1
        assert mock_sleep.await_count == 0

    asyncio.run(run_test())


# ---------------------------------------------------------
# Invalid and unexpected responses
# ---------------------------------------------------------


def test_github_invalid_json_returns_502():
    async def run_test():
        url = "https://api.github.com/repos/example/project"

        response = httpx.Response(
            200,
            content=b"this is not valid JSON",
            request=httpx.Request("GET", url),
        )

        client = AsyncMock()
        client.get = AsyncMock(return_value=response)

        with pytest.raises(RepositoryFetchError) as exc_info:
            await _get_json(client, url)

        assert exc_info.value.status_code == 502
        assert "invalid JSON" in exc_info.value.detail

    asyncio.run(run_test())


def test_github_unexpected_json_shape_returns_502():
    async def run_test():
        url = "https://api.github.com/repos/example/project"

        response = httpx.Response(
            200,
            json=["unexpected", "list"],
            request=httpx.Request("GET", url),
        )

        client = AsyncMock()
        client.get = AsyncMock(return_value=response)

        with pytest.raises(RepositoryFetchError) as exc_info:
            await _get_json(client, url)

        assert exc_info.value.status_code == 502
        assert "unexpected response format" in exc_info.value.detail

    asyncio.run(run_test())


# ---------------------------------------------------------
# Exhausted connection retries
# ---------------------------------------------------------


def test_github_connection_error_after_retries_returns_502():
    async def run_test():
        url = "https://api.github.com/repos/example/project"

        client = AsyncMock()
        client.get = AsyncMock(
            side_effect=[
                httpx.ConnectError("Connection failed"),
                httpx.ConnectError("Connection failed"),
                httpx.ConnectError("Connection failed"),
            ]
        )

        with patch(
            "app.services.repository_analyzer.asyncio.sleep",
            new_callable=AsyncMock,
        ) as mock_sleep:
            with pytest.raises(RepositoryFetchError) as exc_info:
                await _get_json(client, url)

        assert exc_info.value.status_code == 502
        assert client.get.await_count == 3
        assert mock_sleep.await_count == 2

    asyncio.run(run_test())
