import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base, get_db
from app.main import app
from app.models.repository import Repository  # Registers the table


test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestingSessionLocal = sessionmaker(
    bind=test_engine,
    autoflush=False,
    autocommit=False,
)


@pytest.fixture(autouse=True)
def setup_test_database():
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    yield

    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def client():
    def override_get_db():
        db = TestingSessionLocal()

        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_create_repository(client: TestClient) -> None:
    response = client.post(
        "/api/v1/repositories",
        json={
            "github_url": (
                "https://github.com/FASTAPI/FastAPI.git/"
            )
        },
    )

    assert response.status_code == 201

    data = response.json()

    assert data["owner"] == "fastapi"
    assert data["repo_name"] == "fastapi"
    assert data["github_url"] == (
        "https://github.com/fastapi/fastapi"
    )
    assert "id" in data
    assert "created_at" in data


def test_duplicate_repository_returns_409(
    client: TestClient,
) -> None:
    first_response = client.post(
        "/api/v1/repositories",
        json={
            "github_url": "https://github.com/fastapi/fastapi"
        },
    )

    second_response = client.post(
        "/api/v1/repositories",
        json={
            "github_url": (
                "https://github.com/FASTAPI/FASTAPI.git"
            )
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409

def test_invalid_github_url_returns_422(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/repositories",
        json={
            "github_url": "https://example.com/user/repository"
        },
    )

    assert response.status_code == 422

def test_list_repositories(client: TestClient) -> None:
    client.post(
        "/api/v1/repositories",
        json={
            "github_url": "https://github.com/fastapi/fastapi"
        },
    )
    response = client.get("/api/v1/repositories")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["repo_name"] == "fastapi"

def test_pagination_rejects_invalid_limit(
    client: TestClient,
) -> None:
    response = client.get(
        "/api/v1/repositories?limit=1000"
    )

    assert response.status_code == 422