import pytest

from app.core.security import get_password_hash
from app.models.user import User


def register_user(client, email, password="test-password-123"):
    return client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
        },
    )


def login_user(client, email, password="test-password-123"):
    # OAuth2PasswordRequestForm expects form data, not JSON.
    return client.post(
        "/api/v1/auth/token",
        data={
            "username": email,
            "password": password,
        },
    )


def test_register_user_normalizes_email(client):
    response = register_user(
        client,
        "NEW.USER@EXAMPLE.COM",
    )

    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "new.user@example.com"
    assert data["is_active"] is True
    assert "id" in data
    assert "created_at" in data
    assert "hashed_password" not in data


def test_duplicate_registration_returns_conflict(client):
    first = register_user(
        client,
        "duplicate@example.com",
    )
    second = register_user(
        client,
        "DUPLICATE@EXAMPLE.COM",
    )

    assert first.status_code == 201
    assert second.status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {
            "email": "not-an-email",
            "password": "test-password-123",
        },
        {
            "email": "short-password@example.com",
            "password": "short",
        },
    ],
)
def test_registration_rejects_invalid_input(client, payload):
    response = client.post(
        "/api/v1/auth/register",
        json=payload,
    )

    assert response.status_code == 422


def test_login_returns_bearer_token(client):
    registration = register_user(
        client,
        "login.user@example.com",
    )
    assert registration.status_code == 201

    response = login_user(
        client,
        "login.user@example.com",
    )

    assert response.status_code == 200
    data = response.json()
    assert isinstance(data["access_token"], str)
    assert data["access_token"]
    assert data["token_type"] == "bearer"


def test_login_and_profile_endpoint_work_together(client):
    email = "profile.user@example.com"

    registration = register_user(client, email)
    assert registration.status_code == 201

    login_response = login_user(client, email)
    assert login_response.status_code == 200

    token = login_response.json()["access_token"]

    profile_response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert profile_response.status_code == 200
    data = profile_response.json()
    assert data["email"] == email
    assert data["is_active"] is True
    assert "hashed_password" not in data


def test_login_rejects_wrong_password(client):
    registration = register_user(
        client,
        "wrong.password@example.com",
    )
    assert registration.status_code == 201

    response = login_user(
        client,
        "wrong.password@example.com",
        password="incorrect-password",
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["detail"] == "Incorrect email or password"


def test_login_rejects_unknown_email(client):
    response = login_user(
        client,
        "unknown.user@example.com",
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_login_rejects_inactive_user(client, db_session):
    user = User(
        email="inactive.login@example.com",
        hashed_password=get_password_hash("test-password-123"),
        is_active=False,
    )
    db_session.add(user)
    db_session.commit()

    response = login_user(
        client,
        "inactive.login@example.com",
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "User account is inactive"


def test_profile_rejects_missing_token(client):
    response = client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_profile_rejects_invalid_token(client):
    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer invalid.token.value"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
