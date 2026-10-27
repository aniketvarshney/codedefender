import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.request_context import request_id_context


logger = logging.getLogger("app.http")


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """
    Log basic HTTP request information and return a request ID.

    Sensitive request headers, query parameters, and request bodies
    are deliberately excluded from the logs.

    The request ID is also stored in a ContextVar so downstream
    services, including the LLM HTTP helper, can include it in logs.
    """

    async def dispatch(
        self,
        request: Request,
        call_next,
    ) -> Response:
        # Generate a unique ID for this request.
        request_id = str(uuid.uuid4())

        # Make it available to other middleware and exception handlers.
        request.state.request_id = request_id

        # Propagate it to downstream code using the ContextVar.
        request_id_token = request_id_context.set(request_id)

        # Measure elapsed time.
        start_time = time.perf_counter()

        try:
            response = await call_next(request)

            duration_ms = (
                time.perf_counter() - start_time
            ) * 1000

            # Return the ID to the API client.
            response.headers["X-Request-ID"] = request_id

            logger.info(
                "request_completed "
                "request_id=%s method=%s path=%s "
                "status_code=%s duration_ms=%.2f",
                request_id,
                request.method,
                request.url.path,
                response.status_code,
                duration_ms,
            )

            return response

        except Exception as exc:
            duration_ms = (
                time.perf_counter() - start_time
            ) * 1000

            # Avoid logging exception messages, request bodies,
            # authorization headers, or other potentially sensitive data.
            logger.error(
                "request_failed "
                "request_id=%s method=%s path=%s "
                "error_type=%s duration_ms=%.2f",
                request_id,
                request.method,
                request.url.path,
                type(exc).__name__,
                duration_ms,
            )

            # Preserve normal FastAPI exception handling.
            raise

        finally:
            # Restore the previous context, even if the request fails.
            request_id_context.reset(request_id_token)