from app.core.rate_limiter import InMemoryRateLimiter, rate_limiter


def test_requests_are_allowed_until_limit_is_reached():
    now = [100.0]

    limiter = InMemoryRateLimiter(
        clock=lambda: now[0]
    )

    first = limiter.check(
        key="127.0.0.1",
        scope="login",
        limit=2,
        window_seconds=60,
    )

    second = limiter.check(
        key="127.0.0.1",
        scope="login",
        limit=2,
        window_seconds=60,
    )

    third = limiter.check(
        key="127.0.0.1",
        scope="login",
        limit=2,
        window_seconds=60,
    )

    assert first == (True, 0)
    assert second == (True, 0)
    assert third[0] is False
    assert third[1] == 60


def test_expired_requests_no_longer_count():
    now = [100.0]

    limiter = InMemoryRateLimiter(
        clock=lambda: now[0]
    )

    limiter.check(
        key="127.0.0.1",
        scope="login",
        limit=1,
        window_seconds=60,
    )

    blocked, _ = limiter.check(
        key="127.0.0.1",
        scope="login",
        limit=1,
        window_seconds=60,
    )

    assert blocked is False

    # Move beyond the original request's 60-second window.
    now[0] = 161.0

    allowed, retry_after = limiter.check(
        key="127.0.0.1",
        scope="login",
        limit=1,
        window_seconds=60,
    )

    assert allowed is True
    assert retry_after == 0


def test_different_scopes_have_independent_limits():
    limiter = InMemoryRateLimiter(
        clock=lambda: 100.0
    )

    login_result = limiter.check(
        key="127.0.0.1",
        scope="login",
        limit=1,
        window_seconds=60,
    )

    registration_result = limiter.check(
        key="127.0.0.1",
        scope="registration",
        limit=1,
        window_seconds=60,
    )

    assert login_result == (True, 0)
    assert registration_result == (True, 0)


def test_login_endpoint_returns_429_after_limit(client):
    # Reset shared rate-limit state for this test.
    rate_limiter.clear()

    credentials = {
        "username": "nonexistent.user@example.com",
        "password": "incorrect-test-password",
    }

    # Five failed attempts are allowed through to authentication.
    for _ in range(5):
        response = client.post(
            "/api/v1/auth/token",
            data=credentials,
        )

        assert response.status_code == 401

    # The sixth request should be rejected by rate limiting.
    response = client.post(
        "/api/v1/auth/token",
        data=credentials,
    )

    assert response.status_code == 429
    assert "Retry-After" in response.headers
    assert int(response.headers["Retry-After"]) > 0