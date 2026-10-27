import math
import time
from collections import deque
from threading import Lock
from typing import Callable

from fastapi import HTTPException, Request


class InMemoryRateLimiter:
    """
    A thread-safe, per-process rate limiter.

    Requests are grouped by (scope, client key). Each scope must
    use a consistent limit and time window.

    Important:
    This state is not shared between multiple worker processes
    or different application instances.
    """

    def __init__(
        self,
        clock: Callable[[], float] | None = None,
    ):
        self._clock = clock or time.monotonic

        # (scope, client key) -> request timestamps
        self._requests: dict[
            tuple[str, str], deque[float]
        ] = {}

        # scope -> (limit, window_seconds)
        self._policies: dict[str, tuple[int, int]] = {}

        self._lock = Lock()
        self._checks = 0

    def clear(self) -> None:
        """
        Clear stored state. Useful for isolated tests.
        """
        with self._lock:
            self._requests.clear()
            self._policies.clear()
            self._checks = 0

    def check(
        self,
        *,
        key: str,
        scope: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        """
        Return (allowed, retry_after_seconds).

        A successful request consumes one slot.
        A rejected request does not consume another slot.
        """
        if limit < 1 or window_seconds < 1:
            raise ValueError(
                "limit and window_seconds must be positive"
            )

        now = self._clock()

        with self._lock:
            policy = (limit, window_seconds)
            existing_policy = self._policies.get(scope)

            if (
                existing_policy is not None
                and existing_policy != policy
            ):
                raise ValueError(
                    f"Conflicting rate-limit policy for {scope}"
                )

            self._policies[scope] = policy
            self._checks += 1

            # Periodically remove expired buckets to prevent
            # old client keys accumulating indefinitely.
            if self._checks % 256 == 0:
                for bucket_key, timestamps in list(
                    self._requests.items()
                ):
                    bucket_policy = self._policies.get(
                        bucket_key[0]
                    )

                    if bucket_policy is None:
                        del self._requests[bucket_key]
                        continue

                    bucket_window = bucket_policy[1]
                    cutoff = now - bucket_window

                    while (
                        timestamps
                        and timestamps[0] <= cutoff
                    ):
                        timestamps.popleft()

                    if not timestamps:
                        del self._requests[bucket_key]

            bucket_key = (scope, key)

            timestamps = self._requests.setdefault(
                bucket_key, deque()
            )

            cutoff = now - window_seconds

            # Remove requests that are outside the time window.
            while (
                timestamps
                and timestamps[0] <= cutoff
            ):
                timestamps.popleft()

            # Reject requests once the limit has been reached.
            if len(timestamps) >= limit:
                elapsed = now - timestamps[0]

                retry_after = max(
                    1,
                    math.ceil(window_seconds - elapsed),
                )

                return False, retry_after

            timestamps.append(now)

            return True, 0


# Shared across requests handled by this Python process.
rate_limiter = InMemoryRateLimiter()


def rate_limit(
    *,
    scope: str,
    limit: int,
    window_seconds: int,
):
    """
    Create a FastAPI dependency for a rate-limited endpoint.

    The initial identity key is the client IP address.
    """

    async def dependency(request: Request) -> None:
        client_host = (
            request.client.host
            if request.client is not None
            else "unknown"
        )

        allowed, retry_after = rate_limiter.check(
            key=client_host,
            scope=scope,
            limit=limit,
            window_seconds=window_seconds,
        )

        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=(
                    "Too many requests. "
                    "Please try again later."
                ),
                headers={
                    "Retry-After": str(retry_after)
                },
            )

    return dependency