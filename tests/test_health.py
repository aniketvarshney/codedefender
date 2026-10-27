from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_db


def test_liveness_endpoint(client):
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers.get("X-Request-ID")


def test_readiness_endpoint_when_database_is_available(client):
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {
            "database": "ok",
        },
    }


def test_readiness_endpoint_when_database_fails(client):
    class BrokenDatabase:
        def execute(self, statement):
            raise SQLAlchemyError("sensitive database details")

    def override_broken_database():
        yield BrokenDatabase()

    # Preserve the original dependency override used by conftest.py.
    original_override = client.app.dependency_overrides.get(
        get_db
    )

    client.app.dependency_overrides[get_db] = (
        override_broken_database
    )

    try:
        response = client.get("/health/ready")
    finally:
        if original_override is None:
            client.app.dependency_overrides.pop(
                get_db, None
            )
        else:
            client.app.dependency_overrides[get_db] = (
                original_override
            )

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {
            "database": "unavailable",
        },
    }

    assert "sensitive database details" not in response.text
    assert response.headers.get("X-Request-ID")