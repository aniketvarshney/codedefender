from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.core.security import (
    ALGORITHM,
    create_access_token,
    get_current_user,
    get_password_hash,
    verify_password,
)
from app.models.user import User


def make_token(payload, secret=None):
    payload = dict(payload)
    payload.setdefault(
        "exp",
        datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    return jwt.encode(
        payload,
        secret or settings.auth_secret_key,
        algorithm=ALGORITHM,
    )


def assert_unauthorized(callable_):
    with pytest.raises(HTTPException) as exc_info:
        callable_()

    assert exc_info.value.status_code == 401
    assert exc_info.value.headers["WWW-Authenticate"] == "Bearer"


def test_password_hash_and_verification():
    password = "test-password-123"
    hashed = get_password_hash(password)

    assert hashed != password
    assert verify_password(password, hashed)
    assert not verify_password("wrong-password", hashed)


def test_create_access_token_contains_subject_and_expiry():
    token = create_access_token("42")

    payload = jwt.decode(
        token,
        settings.auth_secret_key,
        algorithms=[ALGORITHM],
    )

    assert payload["sub"] == "42"
    assert "iat" in payload
    assert "exp" in payload


def test_get_current_user_returns_existing_active_user(db_session):
    user = User(
        email="security.user@example.com",
        hashed_password="unused-test-hash",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    token = create_access_token(str(user.id))

    result = get_current_user(token=token, db=db_session)

    assert result.id == user.id
    assert result.email == user.email
    assert result.is_active is True


def test_expired_token_is_rejected(db_session):
    token = create_access_token(
        "1",
        expires_delta=timedelta(seconds=-10),
    )

    assert_unauthorized(
        lambda: get_current_user(
            token=token,
            db=db_session,
        )
    )


def test_invalid_signature_is_rejected(db_session):
    token = make_token(
        {"sub": "1"},
        secret="different-test-secret",
    )

    assert_unauthorized(
        lambda: get_current_user(
            token=token,
            db=db_session,
        )
    )


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"sub": 123},
        {"sub": "not-a-number"},
    ],
)
def test_invalid_subject_is_rejected(db_session, payload):
    token = make_token(payload)

    assert_unauthorized(
        lambda: get_current_user(
            token=token,
            db=db_session,
        )
    )


def test_malformed_token_is_rejected(db_session):
    assert_unauthorized(
        lambda: get_current_user(
            token="not.a.valid.jwt",
            db=db_session,
        )
    )


def test_token_for_nonexistent_user_is_rejected(db_session):
    token = create_access_token("999999")

    assert_unauthorized(
        lambda: get_current_user(
            token=token,
            db=db_session,
        )
    )


def test_inactive_user_token_is_rejected(db_session):
    user = User(
        email="inactive.security@example.com",
        hashed_password="unused-test-hash",
        is_active=False,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    token = create_access_token(str(user.id))

    with pytest.raises(HTTPException) as exc_info:
        get_current_user(token=token, db=db_session)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "User account is inactive"
