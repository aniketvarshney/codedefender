from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.models.interview import InterviewSession
from app.schemas.interview import AnswerEvaluation, AnswerRubric
from app.services.question_generator import CodeEvidence

from conftest import TestingSessionLocal


def install_fake_services(monkeypatch: pytest.MonkeyPatch):
    """
    Replace external GitHub and LLM calls with predictable test doubles.

    This ensures that the tests do not make real network requests
    or consume LLM API credits.
    """
    captured_histories = []
    generated_symbols = []

    repository = SimpleNamespace(
        repo_url="https://github.com/example/sample-project",
        owner="example",
        repo_name="sample-project",
        commit_sha="abc123",
        default_branch="main",
        files={
            "app/main.py": (
                "def calculate_total(items):\n"
                "    return sum(item['price'] for item in items)\n"
            ),
        },
        tree_truncated=False,
    )

    candidates = [
        CodeEvidence(
            path="app/main.py",
            symbol="calculate_total",
            start_line=1,
            end_line=2,
            excerpt=(
                "def calculate_total(items):\n"
                "    return sum(item['price'] for item in items)"
            ),
        ),
        CodeEvidence(
            path="app/main.py",
            symbol="validate_item",
            start_line=4,
            end_line=6,
            excerpt=(
                "def validate_item(item):\n"
                "    return 'price' in item"
            ),
        ),
        CodeEvidence(
            path="app/main.py",
            symbol="format_result",
            start_line=8,
            end_line=10,
            excerpt=(
                "def format_result(value):\n"
                "    return f'Result: {value}'"
            ),
        ),
    ]

    async def fake_fetch_repository_source(github_url: str):
        return repository

    def fake_select_code_candidates(repository_source):
        return candidates

    async def fake_generate_first_question(**kwargs):
        evidence = kwargs["evidence"]

        return {
            "question": (
                f"Explain how {evidence.symbol} works."
            ),
            "focus_area": "Code understanding",
        }

    async def fake_evaluate_answer(**kwargs):
        captured_histories.append(
            list(kwargs.get("history") or [])
        )

        return AnswerEvaluation(
            rubric=AnswerRubric(
                technical_correctness=4,
                reasoning=3,
                code_specificity=4,
                tradeoff_awareness=3,
            ),
            strengths=[
                "Identifies the main purpose of the code."
            ],
            gaps=[
                "Could explain edge cases in more detail."
            ],
            feedback=(
                "Good explanation. Discuss input validation "
                "and potential edge cases."
            ),
            next_question=None,
            next_focus_area=None,
        )

    async def fake_generate_question_for_evidence(**kwargs):
        evidence = kwargs["evidence"]

        generated_symbols.append(evidence.symbol)

        return {
            "question": (
                f"Explain the implementation of {evidence.symbol} "
                "and discuss its edge cases."
            ),
            "focus_area": "Code reasoning",
        }

    monkeypatch.setattr(
        "app.api.interviews.fetch_repository_source",
        fake_fetch_repository_source,
    )

    monkeypatch.setattr(
        "app.api.interviews.select_code_candidates",
        fake_select_code_candidates,
    )

    monkeypatch.setattr(
        "app.api.interviews.generate_first_question",
        fake_generate_first_question,
    )

    monkeypatch.setattr(
        "app.api.interviews.evaluate_answer",
        fake_evaluate_answer,
    )

    monkeypatch.setattr(
        "app.api.interviews.generate_question_for_evidence",
        fake_generate_question_for_evidence,
    )

    return captured_histories, generated_symbols


def test_interview_uses_different_code_evidence(
    authenticated_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    test_user_id: int,
) -> None:
    """
    Starting an interview should save an owner and select new evidence
    for the follow-up question when unused evidence is available.
    """
    captured_histories, generated_symbols = install_fake_services(
        monkeypatch
    )

    start_response = authenticated_client.post(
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

    first_question = start_data["current_question"]

    first_symbol = first_question["evidence"]["symbol"]

    assert first_symbol == "calculate_total"

    # Confirm the session is associated with the logged-in user.
    db = TestingSessionLocal()

    try:
        session = db.get(InterviewSession, session_id)

        assert session is not None
        assert session.user_id == test_user_id
        assert session.status == "in_progress"
    finally:
        db.close()

    # Submit an answer to the first question.
    answer_response = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={
            "answer": (
                "The function calculates a total by adding "
                "the price of each item. It should validate "
                "inputs and consider missing price keys."
            )
        },
    )

    assert answer_response.status_code == 200

    answer_data = answer_response.json()

    next_question = answer_data["next_question"]

    assert next_question is not None

    next_symbol = next_question["evidence"]["symbol"]

    # A fresh code symbol should be used for this follow-up.
    assert next_symbol != first_symbol

    assert generated_symbols == [next_symbol]

    # The first question has no previous answered-turn history.
    assert captured_histories == [[]]

    # The session should remain in progress until the last answer.
    assert answer_data["session_status"] == "in_progress"


def test_unknown_session_returns_404(
    authenticated_client: TestClient,
) -> None:
    """An authenticated user cannot submit an answer to a missing session."""
    response = authenticated_client.post(
        "/api/v1/interviews/99999/answers",
        json={
            "answer": "This is a test answer.",
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Interview session not found."


def test_user_cannot_access_another_users_session(
    authenticated_client: TestClient,
    test_user_id: int,
) -> None:
    """The ownership filter must prevent access to another user's session."""
    db = TestingSessionLocal()

    try:
        other_user_id = test_user_id + 1000

        # The nullable owner foreign key supports legacy unowned
        # sessions, but a real owner should reference an existing user.
        from app.models.user import User
        from app.core.security import get_password_hash

        other_user = User(
            email="another.user@example.com",
            hashed_password=get_password_hash(
                "another-test-password"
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
            status="in_progress",
            question_pool=[],
        )

        db.add(session)
        db.commit()
        db.refresh(session)

        session_id = session.id
    finally:
        db.close()

    response = authenticated_client.get(
        f"/api/v1/interviews/{session_id}"
    )

    assert response.status_code == 404