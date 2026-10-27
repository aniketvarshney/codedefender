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
) -> httpx.Response:
    request = httpx.Request("GET", url)

    return httpx.Response(
        status_code,
        json=json_data,
        request=request,
    )


def test_github_retries_temporary_http_error():
    async def run_test():
        url = "https://api.github.com/repos/example/project"

        client = AsyncMock()
        client.get = AsyncMock(
            side_effect=[
                make_response(503, {"message": "unavailable"}, url),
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
                404,
                {"message": "Not Found"},
                url,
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