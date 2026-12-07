import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.core.llm_http import (
    LLM_TIMEOUT,
    post_chat_completion,
)
import logging
from app.core.request_context import request_id_context

URL = "https://api.groq.com/openai/v1/chat/completions"

HEADERS = {
    "Authorization": "Bearer test-only-token",
    "Content-Type": "application/json",
}

PAYLOAD = {
    "model": "test-model",
    "messages": [
        {"role": "user", "content": "Test message"}
    ],
}


def make_response(status_code: int) -> httpx.Response:
    request = httpx.Request("POST", URL)

    return httpx.Response(
        status_code,
        json={"test": True},
        request=request,
    )


def make_mock_client(*post_side_effects):
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.__aexit__.return_value = False

    client.post = AsyncMock(
        side_effect=list(post_side_effects)
    )

    return client


def test_connection_error_is_retried_once():
    async def run_test():
        client = make_mock_client(
            httpx.ConnectError("Connection failed"),
            make_response(200),
        )

        with patch(
            "app.core.llm_http.httpx.AsyncClient",
            return_value=client,
        ) as client_factory:
            with patch(
                "app.core.llm_http.asyncio.sleep",
                new_callable=AsyncMock,
            ) as mock_sleep:
                response = await post_chat_completion(
                    url=URL,
                    headers=HEADERS,
                    payload=PAYLOAD,
                )

        assert response.status_code == 200
        assert client.post.await_count == 2

        mock_sleep.assert_awaited_once_with(0.5)
        client_factory.assert_called_once_with(
            timeout=LLM_TIMEOUT
        )

    asyncio.run(run_test())


def test_http_503_response_is_not_retried():
    async def run_test():
        client = make_mock_client(
            make_response(503),
        )

        with patch(
            "app.core.llm_http.httpx.AsyncClient",
            return_value=client,
        ):
            response = await post_chat_completion(
                url=URL,
                headers=HEADERS,
                payload=PAYLOAD,
            )

        assert response.status_code == 503
        assert client.post.await_count == 1

    asyncio.run(run_test())


def test_read_timeout_is_not_retried():
    async def run_test():
        client = make_mock_client(
            httpx.ReadTimeout("Response timed out"),
        )

        with patch(
            "app.core.llm_http.httpx.AsyncClient",
            return_value=client,
        ):
            with pytest.raises(httpx.ReadTimeout):
                await post_chat_completion(
                    url=URL,
                    headers=HEADERS,
                    payload=PAYLOAD,
                )

        assert client.post.await_count == 1

    asyncio.run(run_test())

def test_connection_failure_stops_after_one_retry():
    async def run_test():
        client = make_mock_client(
            httpx.ConnectError("Connection failed"),
            httpx.ConnectError("Connection failed again"),
        )

        with patch(
            "app.core.llm_http.httpx.AsyncClient",
            return_value=client,
        ):
            with patch(
                "app.core.llm_http.asyncio.sleep",
                new_callable=AsyncMock,
            ) as mock_sleep:
                with pytest.raises(httpx.ConnectError):
                    await post_chat_completion(
                        url=URL,
                        headers=HEADERS,
                        payload=PAYLOAD,
                    )

        # One original attempt plus one retry.
        assert client.post.await_count == 2
        mock_sleep.assert_awaited_once_with(0.5)

    asyncio.run(run_test())

def test_llm_request_log_includes_correlation_id_without_secrets(
    caplog,
):
    async def run_test():
        client = make_mock_client(make_response(200))

        token = request_id_context.set("test-request-123")

        try:
            with patch(
                "app.core.llm_http.httpx.AsyncClient",
                return_value=client,
            ):
                with caplog.at_level(
                    logging.INFO,
                    logger="app.llm",
                ):
                    response = await post_chat_completion(
                        url=URL,
                        headers=HEADERS,
                        payload=PAYLOAD,
                    )
        finally:
            request_id_context.reset(token)

        assert response.status_code == 200

    asyncio.run(run_test())

    assert "llm_request_completed" in caplog.text
    assert "test-request-123" in caplog.text
    assert "status_code=200" in caplog.text
    assert "duration_ms=" in caplog.text

    # The authorization token and candidate prompt must not be logged.
    assert HEADERS["Authorization"] not in caplog.text
    assert "Test message" not in caplog.text



@pytest.mark.parametrize("retry_after, attempts", [("14", 2), ("60", 1), ("", 1)])
def test_rate_limit_retries_only_within_wait_budget(retry_after, attempts):
    async def run_test():
        limited = make_response(429)
        limited.headers["Retry-After"] = retry_after
        client = make_mock_client(limited, make_response(200))
        with (
            patch("app.core.llm_http.httpx.AsyncClient", return_value=client),
            patch("app.core.llm_http.asyncio.sleep", new_callable=AsyncMock) as sleep,
        ):
            response = await post_chat_completion(
                url=URL, headers=HEADERS, payload=PAYLOAD
            )
        assert client.post.await_count == attempts
        if attempts == 2:
            assert response.status_code == 200
            sleep.assert_awaited_once_with(14.0)
        else:
            assert response.status_code == 429
            sleep.assert_not_awaited()

    asyncio.run(run_test())
