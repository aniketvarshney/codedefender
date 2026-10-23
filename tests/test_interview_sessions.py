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
) -> tuple[list[list[dict]], list[str]]:
    """Replace GitHub and LLM services with deterministic fakes."""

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
                    "\n"
                    "def calculate_average(items):\n"
                    "    total = 0\n"
                    "    count = 0\n"
                    "    for item in items:\n"
                    "        total += item['price']\n"
                    "        count += 1\n"
                    "    if count == 0:\n"
                    "        return 0\n"
                    "    return total / count\n"
                ),
            )
        ],
        tree_truncated=False,
    )

    captured_histories: list[list[dict]] = []
    generated_symbols: list[str] = []

    async def fake_fetch_repository_source(github_url: str):
        return repository

    async def fake_generate_first_question(
        repository,
        evidence,
        difficulty,
        focus,
    ):
        return {
            "question": (
                f"Explain how {evidence.symbol} works."
            ),
            "focus_area": "Python implementation",
        }

    async def fake_generate_question_for_evidence(
        owner,
        repo_name,
        evidence,
        difficulty,
        focus,
        previous_questions=None,
        learning_gaps=None,
    ):
        generated_symbols.append(evidence.symbol)

        return {
            "question": (
                f"What edge cases should {evidence.symbol} handle?"
            ),
            "focus_area": "Error handling and edge cases",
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
        assert generate_follow_up is False
        captured_histories.append(history or [])

        return AnswerEvaluation(
            rubric=AnswerRubric(
                technical_correctness=4,
                reasoning=3,
                code_specificity=4,
                tradeoff_awareness=3,
            ),
            strengths=[
                "Identifies the main implementation behavior.",
            ],
            gaps=[
                "Could explain edge cases more clearly.",
            ],
            feedback=(
                "The answer explains the main operation. "
                "Consider discussing edge cases."
            ),
            next_question=None,
            next_focus_area=None,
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
        "app.api.interviews.generate_question_for_evidence",
        fake_generate_question_for_evidence,
    )

    monkeypatch.setattr(
        "app.api.interviews.evaluate_answer",
        fake_evaluate_answer,
    )

    return captured_histories, generated_symbols


def test_interview_uses_different_code_evidence(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_histories, generated_symbols = install_fake_services(
        monkeypatch
    )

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

    first_symbol = (
        start_data["current_question"]["evidence"]["symbol"]
    )

    assert start_data["status"] == "in_progress"
    assert captured_histories == []

    first_answer_response = client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={
            "answer": (
                "The function loops through the items "
                "and adds their prices."
            )
        },
    )

    assert first_answer_response.status_code == 200

    first_answer_data = first_answer_response.json()

    assert first_answer_data["score"] == 4
    assert first_answer_data["questions_answered"] == 1
    assert first_answer_data["session_status"] == "in_progress"

    next_question = first_answer_data["next_question"]

    assert next_question is not None
    assert next_question["turn_number"] == 2

    second_symbol = next_question["evidence"]["symbol"]

    assert second_symbol != first_symbol
    assert generated_symbols == [second_symbol]

    # First evaluation contains no prior interview answers.
    assert captured_histories[0] == []

    # Retrieve the stored session and current question.
    state_response = client.get(
        f"/api/v1/interviews/{session_id}"
    )

    assert state_response.status_code == 200

    state_data = state_response.json()

    assert state_data["questions_answered"] == 1
    assert (
        state_data["current_question"]["evidence"]["symbol"]
        == second_symbol
    )

    second_answer_response = client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={
            "answer": (
                "A missing price key can raise KeyError. "
                "The implementation also needs to consider "
                "the empty collection case."
            )
        },
    )

    assert second_answer_response.status_code == 200

    second_answer_data = second_answer_response.json()

    assert second_answer_data["questions_answered"] == 2
    assert second_answer_data["session_status"] == "completed"
    assert second_answer_data["next_question"] is None

    # The second evaluation received the first answer's saved history.
    assert len(captured_histories) == 2
    assert len(captured_histories[1]) == 1
    assert captured_histories[1][0]["turn_number"] == 1
    assert captured_histories[1][0]["score"] == 4

    assert captured_histories[1][0]["gaps"] == [
        "Could explain edge cases more clearly."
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