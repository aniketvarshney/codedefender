import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base, get_db
from app.main import app
from app.models.interview import (
    InterviewSession,
    InterviewTurn,
)
from app.schemas.interview import StudyReportContent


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
def reset_test_database():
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


def test_report_is_saved_and_reused(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    calls = []

    async def fake_generate_study_report(**kwargs):
        calls.append(kwargs)

        return StudyReportContent(
            summary=(
                "The candidate explains basic Python behavior "
                "well but needs more practice with edge cases."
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

    monkeypatch.setattr(
        "app.api.interviews.generate_study_report",
        fake_generate_study_report,
    )

    # Seed a completed interview in the test database.
    db = TestingSessionLocal()

    session = InterviewSession(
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
                strengths=["Explains the loop."],
                gaps=["Could discuss exceptions."],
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
                strengths=["Recognizes a potential failure."],
                gaps=["Needs a more precise explanation of KeyError."],
                feedback="Explain the specific exception.",
            ),
        ]
    )

    db.commit()
    session_id = session.id
    db.close()

    # First request generates and saves the report.
    first = client.post(
        f"/api/v1/interviews/{session_id}/report"
    )

    assert first.status_code == 200
    assert first.json()["questions_answered"] == 2
    assert first.json()["overall_score"] == 3.5
    assert first.json()["study_plan"][0]["priority"] == "high"
    assert len(calls) == 1

    # Second request reuses the saved report.
    second = client.post(
        f"/api/v1/interviews/{session_id}/report"
    )

    assert second.status_code == 200
    assert second.json() == first.json()
    assert len(calls) == 1

    # Explicit regeneration should invoke the generator again.
    regenerated = client.post(
        f"/api/v1/interviews/{session_id}/report?regenerate=true"
    )

    assert regenerated.status_code == 200
    assert len(calls) == 2


def test_report_requires_completed_session(
    client: TestClient,
):
    db = TestingSessionLocal()

    session = InterviewSession(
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

    session_id = session.id
    db.close()

    response = client.post(
        f"/api/v1/interviews/{session_id}/report"
    )

    assert response.status_code == 409


def test_report_returns_404_for_unknown_session(
    client: TestClient,
):
    response = client.post(
        "/api/v1/interviews/99999/report"
    )

    assert response.status_code == 404