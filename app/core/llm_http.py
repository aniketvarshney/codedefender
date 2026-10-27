import asyncio
import logging
import time

import httpx

from app.core.request_context import request_id_context


logger = logging.getLogger("app.llm")

LLM_TIMEOUT = httpx.Timeout(
    connect=5.0,
    read=45.0,
    write=15.0,
    pool=5.0,
)

# One original attempt plus one retry for connection failures.
LLM_MAX_ATTEMPTS = 2
LLM_RETRY_BACKOFF_SECONDS = 0.5


def _current_request_id() -> str:
    return request_id_context.get() or "no-request-id"


async def post_chat_completion(
    *,
    url: str,
    headers: dict[str, str],
    payload: dict,
) -> httpx.Response:
    """
    Send an LLM chat-completion request with bounded retries.

    Logs request ID, attempt number, HTTP status, elapsed time,
    and exception type. Never logs prompts, response bodies,
    authorization headers, or API keys.
    """

    async with httpx.AsyncClient(
        timeout=LLM_TIMEOUT,
    ) as client:

        for attempt in range(LLM_MAX_ATTEMPTS):
            attempt_started = time.perf_counter()
            attempt_number = attempt + 1

            try:
                response = await client.post(
                    url,
                    headers=headers,
                    json=payload,
                )

            except (
                httpx.ConnectError,
                httpx.ConnectTimeout,
                httpx.PoolTimeout,
            ) as exc:
                duration_ms = (
                    time.perf_counter() - attempt_started
                ) * 1000

                will_retry = (
                    attempt_number < LLM_MAX_ATTEMPTS
                )

                logger.warning(
                    "llm_connection_failure "
                    "request_id=%s attempt=%s max_attempts=%s "
                    "error_type=%s retrying=%s duration_ms=%.2f",
                    _current_request_id(),
                    attempt_number,
                    LLM_MAX_ATTEMPTS,
                    type(exc).__name__,
                    will_retry,
                    duration_ms,
                )

                if not will_retry:
                    raise

                delay = (
                    LLM_RETRY_BACKOFF_SECONDS
                    * (2**attempt)
                )

                await asyncio.sleep(delay)
                continue

            except httpx.TimeoutException as exc:
                duration_ms = (
                    time.perf_counter() - attempt_started
                ) * 1000

                logger.warning(
                    "llm_request_timeout "
                    "request_id=%s attempt=%s error_type=%s "
                    "retrying=false duration_ms=%.2f",
                    _current_request_id(),
                    attempt_number,
                    type(exc).__name__,
                    duration_ms,
                )

                # A read/write timeout may happen after the provider
                # has processed the request, so do not retry it.
                raise

            except httpx.RequestError as exc:
                duration_ms = (
                    time.perf_counter() - attempt_started
                ) * 1000

                logger.warning(
                    "llm_transport_failure "
                    "request_id=%s attempt=%s error_type=%s "
                    "retrying=false duration_ms=%.2f",
                    _current_request_id(),
                    attempt_number,
                    type(exc).__name__,
                    duration_ms,
                )

                raise

            duration_ms = (
                time.perf_counter() - attempt_started
            ) * 1000

            log_method = (
                logger.warning
                if response.status_code >= 400
                else logger.info
            )

            log_method(
                "llm_request_completed "
                "request_id=%s attempt=%s status_code=%s "
                "duration_ms=%.2f",
                _current_request_id(),
                attempt_number,
                response.status_code,
                duration_ms,
            )

            # Return HTTP error responses to the service so its
            # existing status/error handling remains in control.
            return response

    raise RuntimeError("LLM request ended unexpectedly.")