import pytest
from fastapi.testclient import TestClient

from app.models.interview import InterviewSession, InterviewTurn
from app.schemas.interview import StudyReportContent

from conftest import TestingSessionLocal


def make_fake_report() -> StudyReportContent:
    """Build a consistent report without making a real LLM call."""
    return StudyReportContent(
        summary=(
            "The candidate explains basic Python behavior well "
            "but needs more practice with edge cases."
        ),
        strengths=[
            "Explains the main loop correctly.",
        ],
        development_areas=[
            "Needs stronger reasoning about missing keys.",
        ],
        study_plan=[
            {
                "priority": "high",
                "topic": "Python exception handling",
                "reason": (
                    "The answer did not clearly explain "
                    "the missing-key case."
                ),
                "learning_actions": [
                    "Review KeyError.",
                    "Write validation tests.",
                ],
                "practice_task": (
                    "Write a function that validates dictionary "
                    "inputs before calculating a total."
                ),
                "success_criterion": (
                    "Tests cover missing keys and invalid values."
                ),
            },
        ],
        evaluation_limitations=(
            "This report uses LLM-generated scores that have "
            "not been independently verified by multiple reviewers."
        ),
    )


def seed_completed_session(
    user_id: int,
) -> int:
    """Create a completed interview with two evaluated answers."""
    db = TestingSessionLocal()

    try:
        session = InterviewSession(
            user_id=user_id,
            repository_url="https://github.com/example/project",
            owner="example",
            repo_name="project",
            commit_sha="abc123",
            difficulty="intermediate",
            focus="python",
            max_questions=2,
            status="completed",
            question_pool=[],
        )

        db.add(session)
        db.flush()

        db.add_all(
            [
                InterviewTurn(
                    session_id=session.id,
                    turn_number=1,
                    question="Explain the loop.",
                    focus_area="Python control flow",
                    evidence_path="app/main.py",
                    evidence_symbol="calculate_total",
                    evidence_start_line=1,
                    evidence_end_line=5,
                    evidence_excerpt="total += item['price']",
                    answer="The loop adds each price.",
                    score=4,
                    rubric={
                        "technical_correctness": 4,
                        "reasoning": 4,
                        "code_specificity": 4,
                        "tradeoff_awareness": 4,
                    },
                    strengths=[
                        "Explains the loop."
                    ],
                    gaps=[
                        "Could discuss exceptions."
                    ],
                    feedback="Good basic explanation.",
                ),
                InterviewTurn(
                    session_id=session.id,
                    turn_number=2,
                    question="What if the key is missing?",
                    focus_area="Error handling",
                    evidence_path="app/main.py",
                    evidence_symbol="calculate_total",
                    evidence_start_line=1,
                    evidence_end_line=5,
                    evidence_excerpt="total += item['price']",
                    answer="It may fail.",
                    score=3,
                    rubric={
                        "technical_correctness": 3,
                        "reasoning": 2,
                        "code_specificity": 3,
                        "tradeoff_awareness": 4,
                    },
                    strengths=[
                        "Recognizes a potential failure."
                    ],
                    gaps=[
                        "Needs a more precise explanation of KeyError."
                    ],
                    feedback="Explain the specific exception.",
                ),
            ]
        )

        db.commit()
        db.refresh(session)

        return session.id

    finally:
        db.close()


def test_report_is_saved_and_reused(
    authenticated_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    test_user_id: int,
) -> None:
    """
    The first report request generates a report.
    The second reuses the cache.
    The regenerate query parameter forces a fresh report.
    """
    calls = []

    async def fake_generate_study_report(**kwargs):
        calls.append(kwargs)
        return make_fake_report()

    monkeypatch.setattr(
        "app.api.interviews.generate_study_report",
        fake_generate_study_report,
    )

    session_id = seed_completed_session(test_user_id)

    # First request: generate and save the report.
    first = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/report"
    )

    assert first.status_code == 200

    first_data = first.json()

    assert first_data["session_id"] == session_id
    assert first_data["repository_url"] == (
        "https://github.com/example/project"
    )
    assert first_data["questions_answered"] == 2
    assert first_data["overall_score"] == 3.5
    assert first_data["summary"] == (
        "The candidate explains basic Python behavior well "
        "but needs more practice with edge cases."
    )
    assert len(first_data["study_plan"]) == 1

    assert len(calls) == 1

    # Second request: retrieve cached report without another LLM call.
    second = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/report"
    )

    assert second.status_code == 200
    assert second.json() == first_data
    assert len(calls) == 1

    # Third request: explicitly regenerate the report.
    regenerated = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/report",
        params={"regenerate": "true"},
    )

    assert regenerated.status_code == 200
    assert regenerated.json()["session_id"] == session_id
    assert len(calls) == 2


def test_report_requires_completed_session(
    authenticated_client: TestClient,
    test_user_id: int,
) -> None:
    """A report cannot be generated for an in-progress interview."""
    db = TestingSessionLocal()

    try:
        session = InterviewSession(
            user_id=test_user_id,
            repository_url="https://github.com/example/project",
            owner="example",
            repo_name="project",
            commit_sha="abc123",
            difficulty="intermediate",
            focus="python",
            max_questions=2,
            status="in_progress",
            question_pool=[],
        )

        db.add(session)
        db.commit()
        db.refresh(session)

        session_id = session.id

    finally:
        db.close()

    response = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/report"
    )

    assert response.status_code == 409
    assert "Complete the interview" in response.json()["detail"]


def test_report_returns_404_for_unknown_session(
    authenticated_client: TestClient,
) -> None:
    """A request for a nonexistent report returns 404."""
    response = authenticated_client.post(
        "/api/v1/interviews/99999/report"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Interview session not found."


def test_report_is_not_accessible_to_another_user(
    authenticated_client: TestClient,
    test_user_id: int,
) -> None:
    """Reports must remain private to the user who owns the session."""
    from app.core.security import get_password_hash
    from app.models.user import User

    db = TestingSessionLocal()

    try:
        other_user = User(
            email="report.owner@example.com",
            hashed_password=get_password_hash(
                "report-test-password"
            ),
            is_active=True,
        )

        db.add(other_user)
        db.commit()
        db.refresh(other_user)

        session = InterviewSession(
            user_id=other_user.id,
            repository_url="https://github.com/example/project",
            owner="example",
            repo_name="project",
            commit_sha="abc123",
            difficulty="intermediate",
            focus="python",
            max_questions=2,
            status="completed",
            question_pool=[],
        )

        db.add(session)
        db.commit()
        db.refresh(session)

        session_id = session.id

    finally:
        db.close()

    response = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/report"
    )

    assert response.status_code == 404