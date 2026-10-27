from datetime import datetime

from conftest import TestingSessionLocal
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models.interview import InterviewSession
from app.models.user import User


def create_test_user(email: str) -> int:
    with TestingSessionLocal() as db:
        user = User(
            email=email,
            hashed_password="test-only-hash",
            is_active=True,
        )

        db.add(user)
        db.commit()
        db.refresh(user)

        return user.id


def create_test_session(
    user_id: int,
    repo_name: str,
    session_status: str,
) -> int:
    fixed_time = datetime(2026, 1, 1, 12, 0, 0)

    with TestingSessionLocal() as db:
        session = InterviewSession(
            user_id=user_id,
            repository_url=f"https://github.com/example/{repo_name}",
            owner="example",
            repo_name=repo_name,
            commit_sha="abc123",
            difficulty="medium",
            focus="general",
            max_questions=5,
            status=session_status,
            created_at=fixed_time,
            updated_at=fixed_time,
        )

        db.add(session)
        db.commit()
        db.refresh(session)

        return session.id


def test_history_pagination_and_status_filter(
    authenticated_client: TestClient,
    test_user_id: int,
):
    # Three sessions belong to the authenticated user.
    first_id = create_test_session(
        test_user_id, "repo-a", "completed"
    )
    second_id = create_test_session(
        test_user_id, "repo-b", "in_progress"
    )
    third_id = create_test_session(
        test_user_id, "repo-c", "completed"
    )

    # This session belongs to a different user.
    other_user_id = create_test_user(
        "another.user@example.com"
    )
    create_test_session(
        other_user_id, "private-repo", "completed"
    )

    # Request the first page.
    response = authenticated_client.get(
        "/api/v1/interviews",
        params={
            "page": 1,
            "page_size": 2,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["page"] == 1
    assert data["page_size"] == 2
    assert data["total"] == 3
    assert data["total_pages"] == 2
    assert len(data["items"]) == 2

    # Equal timestamps are resolved by descending session ID.
    assert [
        item["session_id"] for item in data["items"]
    ] == [third_id, second_id]

    assert all(
        item["repo_name"] != "private-repo"
        for item in data["items"]
    )

    # Filter to completed sessions.
    response = authenticated_client.get(
        "/api/v1/interviews",
        params={"status": "completed"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["total"] == 2
    assert {
        item["repo_name"] for item in data["items"]
    } == {"repo-a", "repo-c"}

    assert first_id in {
        item["session_id"] for item in data["items"]
    }


def test_history_rejects_invalid_pagination(
    authenticated_client: TestClient,
):
    response = authenticated_client.get(
        "/api/v1/interviews",
        params={"page": 0},
    )

    assert response.status_code == 422

    response = authenticated_client.get(
        "/api/v1/interviews",
        params={"page_size": 101},
    )

    assert response.status_code == 422


def test_delete_owned_interview(
    authenticated_client: TestClient,
    test_user_id: int,
):
    session_id = create_test_session(
        test_user_id, "repo-to-delete", "completed"
    )

    response = authenticated_client.delete(
        f"/api/v1/interviews/{session_id}"
    )

    assert response.status_code == 204
    assert response.content == b""

    # The deleted session should no longer be accessible.
    response = authenticated_client.get(
        f"/api/v1/interviews/{session_id}"
    )

    assert response.status_code == 404

    # It should also disappear from history.
    response = authenticated_client.get(
        "/api/v1/interviews"
    )

    assert response.status_code == 200
    assert response.json()["total"] == 0


def test_user_cannot_delete_another_users_interview(
    authenticated_client: TestClient,
    test_user_id: int,
):
    other_user_id = create_test_user(
        "owner.of.session@example.com"
    )

    foreign_session_id = create_test_session(
        other_user_id,
        "another-users-repo",
        "completed",
    )

    response = authenticated_client.delete(
        f"/api/v1/interviews/{foreign_session_id}"
    )

    assert response.status_code == 404

    # Verify that the other user's record still exists.
    with TestingSessionLocal() as db:
        session = db.scalar(
            select(InterviewSession).where(
                InterviewSession.id == foreign_session_id
            )
        )

        assert session is not None
        assert session.user_id == other_user_id
        assert session.user_id != test_user_id