import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base, get_db
from app.main import app
from app.schemas.interview import AnswerEvaluation, AnswerRubric
from app.services.repository_analyzer import (
    RepositorySource,
    SourceFile,
)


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


def install_fake_services(
    monkeypatch: pytest.MonkeyPatch,
) -> list[list[dict]]:
    """Replace external services with deterministic test responses."""

    repository = RepositorySource(
        owner="example",
        repo_name="sample-project",
        repo_url="https://github.com/example/sample-project",
        default_branch="main",
        commit_sha="abc123",
        files=[
            SourceFile(
                path="app/calculator.py",
                sha="def456",
                content=(
                    "def calculate_total(items):\n"
                    "    total = 0\n"
                    "    for item in items:\n"
                    "        total += item['price']\n"
                    "    return total\n"
                ),
            )
        ],
        tree_truncated=False,
    )

    captured_histories: list[list[dict]] = []

    async def fake_fetch_repository_source(
        github_url: str,
    ):
        return repository

    async def fake_generate_first_question(
        repository,
        evidence,
        difficulty,
        focus,
    ):
        return {
            "question": (
                "How does calculate_total compute a result?"
            ),
            "focus_area": "Python data handling",
        }

    async def fake_evaluate_answer(
        question,
        answer,
        evidence_path,
        evidence_excerpt,
        difficulty,
        focus,
        generate_follow_up,
        history=None,
    ):
        captured_histories.append(history or [])

        if generate_follow_up:
            next_question = (
                "What happens if an item does not contain "
                "the expected price field?"
            )
            next_focus_area = "Error handling and edge cases"
        else:
            next_question = None
            next_focus_area = None

        return AnswerEvaluation(
            rubric=AnswerRubric(
                technical_correctness=4,
                reasoning=3,
                code_specificity=4,
                tradeoff_awareness=3,
            ),
            strengths=[
                "Identifies the role of the loop.",
            ],
            gaps=[
                "Could explain missing-field behavior more clearly.",
            ],
            feedback=(
                "The answer explains the main operation. "
                "Consider discussing invalid input and edge cases."
            ),
            next_question=next_question,
            next_focus_area=next_focus_area,
        )

    monkeypatch.setattr(
        "app.api.interviews.fetch_repository_source",
        fake_fetch_repository_source,
    )

    monkeypatch.setattr(
        "app.api.interviews.generate_first_question",
        fake_generate_first_question,
    )

    monkeypatch.setattr(
        "app.api.interviews.evaluate_answer",
        fake_evaluate_answer,
    )

    return captured_histories


def test_interview_lifecycle(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_histories = install_fake_services(monkeypatch)

    # Start an interview.
    start_response = client.post(
        "/api/v1/interviews/start",
        json={
            "github_url": (
                "https://github.com/example/sample-project"
            ),
            "difficulty": "intermediate",
            "focus": "python",
            "max_questions": 2,
        },
    )

    assert start_response.status_code == 201

    start_data = start_response.json()
    session_id = start_data["session_id"]

    assert start_data["status"] == "in_progress"
    assert start_data["current_question"]["turn_number"] == 1

    # Submit the first answer. The agent should create a follow-up.
    first_answer_response = client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={
            "answer": (
                "The function loops through the items "
                "and adds each price to the running total."
            ),
        },
    )

    assert first_answer_response.status_code == 200

    first_answer_data = first_answer_response.json()

    assert first_answer_data["score"] == 4
    assert first_answer_data["questions_answered"] == 1
    assert first_answer_data["session_status"] == "in_progress"
    assert first_answer_data["next_question"]["turn_number"] == 2

    # The first evaluation has no prior answered turns.
    assert captured_histories[0] == []

    # Check that the session now points to the next question.
    state_response = client.get(
        f"/api/v1/interviews/{session_id}"
    )

    assert state_response.status_code == 200

    state_data = state_response.json()

    assert state_data["questions_answered"] == 1
    assert state_data["current_question"]["turn_number"] == 2

    # Submit the second answer.
    second_answer_response = client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={
            "answer": (
                "A missing price field would raise a KeyError "
                "when the function tries to read item['price']."
            ),
        },
    )

    assert second_answer_response.status_code == 200

    second_answer_data = second_answer_response.json()

    assert second_answer_data["questions_answered"] == 2
    assert second_answer_data["session_status"] == "completed"
    assert second_answer_data["next_question"] is None

    # The second evaluation received the previous answer and its gaps.
    assert len(captured_histories[1]) == 1
    assert captured_histories[1][0]["turn_number"] == 1
    assert captured_histories[1][0]["score"] == 4
    assert captured_histories[1][0]["gaps"] == [
        "Could explain missing-field behavior more clearly."
    ]

    # Completed sessions remain retrievable.
    final_state = client.get(
        f"/api/v1/interviews/{session_id}"
    )

    assert final_state.status_code == 200
    assert final_state.json()["status"] == "completed"
    assert final_state.json()["current_question"] is None


def test_unknown_session_returns_404(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/interviews/99999/answers",
        json={
            "answer": "This is a test answer.",
        },
    )

    assert response.status_code == 404