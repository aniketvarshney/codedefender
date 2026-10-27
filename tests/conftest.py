import os

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from app.core.rate_limiter import rate_limiter

# Set test-only defaults before importing the application settings.
os.environ.setdefault(
    "DATABASE_URL",
    "sqlite+pysqlite:///:memory:",
)
os.environ.setdefault(
    "AUTH_SECRET_KEY",
    "test-only-secret-key-for-codedefender-123456789",
)

from app.core.security import get_current_user, get_password_hash
from app.db.session import Base, get_db
from app.main import app
from app.models.interview import InterviewSession, InterviewTurn
from app.models.user import User


# ---------------------------------------------------------
# Test database
# ---------------------------------------------------------

test_engine = create_engine(
    "sqlite+pysqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestingSessionLocal = sessionmaker(
    bind=test_engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


@pytest.fixture(autouse=True)
def reset_test_database():
    rate_limiter.clear()
    """
    Give each test a clean database.

    The same in-memory SQLite engine is used by direct test
    sessions and requests handled by the FastAPI TestClient.
    """
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    yield

    Base.metadata.drop_all(bind=test_engine)


def override_get_db():
    """Use the SQLite test database instead of the real database."""
    db = TestingSessionLocal()

    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------
# Shared test user
# ---------------------------------------------------------

TEST_USER_EMAIL = "test.user@example.com"


def get_or_create_test_user(db: Session) -> User:
    """Create the default authenticated test user when necessary."""
    user = db.scalar(
        select(User).where(
            User.email == TEST_USER_EMAIL
        )
    )

    if user is None:
        user = User(
            email=TEST_USER_EMAIL,
            hashed_password=get_password_hash(
                "test-only-password"
            ),
            is_active=True,
        )

        db.add(user)
        db.commit()
        db.refresh(user)

    return user


def override_get_current_user(
    db: Session = Depends(get_db),
) -> User:
    """
    Return a test user for authenticated endpoint tests.

    This replaces authentication only inside the test client.
    Production routes still use real JWT validation.
    """
    return get_or_create_test_user(db)


@pytest.fixture
def test_user_id() -> int:
    """Provide the ID of the default test user."""
    db = TestingSessionLocal()

    try:
        user = get_or_create_test_user(db)
        return user.id
    finally:
        db.close()


# ---------------------------------------------------------
# Test clients
# ---------------------------------------------------------

@pytest.fixture
def client():
    """
    Regular TestClient.

    Database requests use SQLite, but authentication remains
    real unless a test explicitly requests authenticated_client.
    """
    original_overrides = app.dependency_overrides.copy()

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)


@pytest.fixture
def authenticated_client(client: TestClient):
    """
    TestClient whose requests use a persisted test user.

    Use this fixture for interview endpoints that require login.
    """
    original_override = app.dependency_overrides.get(
        get_current_user
    )

    had_original_override = (
        get_current_user in app.dependency_overrides
    )

    app.dependency_overrides[
        get_current_user
    ] = override_get_current_user

    try:
        yield client
    finally:
        if had_original_override:
            app.dependency_overrides[
                get_current_user
            ] = original_override
        else:
            app.dependency_overrides.pop(
                get_current_user,
                None,
            )


@pytest.fixture
def db_session():
    """Provide a database session directly to a test."""
    db = TestingSessionLocal()

    try:
        yield db
    finally:
        db.close()