from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from app.schemas.interview import AnswerEvaluation, AnswerRubric
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.interview import InterviewSession, InterviewTurn
from app.services.answer_evaluator import AnswerEvaluatorError
from app.services.question_generator import (
    CodeEvidence,
    LLMServiceError,
)

from conftest import TestingSessionLocal



def assert_interview_answer_remains_saved(
    session_id,
    expected_status,
    expected_answers,
):
    with TestingSessionLocal() as db:
        session = db.get(InterviewSession, session_id)
        turns = (
            db.query(InterviewTurn)
            .filter_by(session_id=session_id)
            .order_by(InterviewTurn.turn_number)
            .all()
        )

        assert session is not None
        assert session.status == expected_status
        assert [turn.answer for turn in turns] == expected_answers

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

    def fake_select_code_candidates(
        repository_source,
        max_candidates=10,
    ):
        return candidates[:max_candidates]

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

        # Another user's interview must not be viewable.
    response = authenticated_client.get(
        f"/api/v1/interviews/{session_id}"
    )

    assert response.status_code == 404

    # Another user must not be able to submit an answer either.
    answer_response = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={
            "answer": "This answer must not be processed.",
        },
    )

    assert answer_response.status_code == 404
    assert (
        answer_response.json()["detail"]
        == "Interview session not found."
    )

def start_state_test_interview(client, max_questions=2):
    """Start an interview using the mocked services in this test module."""
    response = client.post(
        "/api/v1/interviews/start",
        json={
            "github_url": "https://github.com/example/sample-project",
            "difficulty": "intermediate",
            "focus": "python",
            "max_questions": max_questions,
        },
    )

    assert response.status_code == 201, response.text
    return response.json()["session_id"]


def assert_interview_answer_remains_unsaved(session_id):
    """Verify a failed request did not partially update the interview."""
    with TestingSessionLocal() as db:
        session = db.get(InterviewSession, session_id)
        turns = (
            db.query(InterviewTurn)
            .filter_by(session_id=session_id)
            .all()
        )

        assert session is not None
        assert session.status == "in_progress"
        assert len(turns) == 1
        assert turns[0].answer is None
        assert turns[0].score is None


def test_evaluator_failure_does_not_update_interview(
    authenticated_client,
    monkeypatch,
):
    install_fake_services(monkeypatch)
    session_id = start_state_test_interview(authenticated_client)

    async def fail_evaluation(**kwargs):
        raise AnswerEvaluatorError("Simulated evaluator failure")

    monkeypatch.setattr(
        "app.api.interviews.evaluate_answer",
        fail_evaluation,
    )

    response = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={"answer": "My test answer."},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "Simulated evaluator failure"
    assert_interview_answer_remains_unsaved(session_id)


def test_follow_up_generation_failure_preserves_evaluated_answer(
    authenticated_client,
    monkeypatch,
):
    install_fake_services(monkeypatch)
    session_id = start_state_test_interview(authenticated_client)

    async def fail_question_generation(**kwargs):
        raise LLMServiceError("Simulated question generation failure")

    monkeypatch.setattr(
        "app.api.interviews.generate_question_for_evidence",
        fail_question_generation,
    )

    response = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={"answer": "My test answer."},
    )

    assert response.status_code == 502
    assert (
        response.json()["detail"]
        == "Simulated question generation failure"
    )
    path = f"/api/v1/interviews/{session_id}"
    state = authenticated_client.get(path).json()
    assert state["questions_answered"] == 1
    assert state["current_question"] is None

    install_fake_services(monkeypatch)

    async def unexpected_evaluation(**kwargs):
        pytest.fail("Retry must reuse the saved evaluation")

    monkeypatch.setattr("app.api.interviews.evaluate_answer", unexpected_evaluation)
    retry = authenticated_client.post(f"{path}/answers", json={})
    assert retry.status_code == 200, retry.text
    assert retry.json()["next_question"]["turn_number"] == 2


def test_database_commit_failure_rolls_back_answer(
    authenticated_client,
    monkeypatch,
):
    install_fake_services(monkeypatch)
    session_id = start_state_test_interview(authenticated_client)

    def fail_commit(self, *args, **kwargs):
        raise SQLAlchemyError("Simulated database failure")

    # Patch only after interview creation so setup can commit normally.
    monkeypatch.setattr(Session, "commit", fail_commit)

    response = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={"answer": "My test answer."},
    )

    assert response.status_code == 500
    assert (
        response.json()["detail"]
        == "Could not save the evaluated answer."
    )
    assert_interview_answer_remains_unsaved(session_id)


def test_completed_interview_rejects_another_answer(
    authenticated_client,
    monkeypatch,
):
    install_fake_services(monkeypatch)
    session_id = start_state_test_interview(
        authenticated_client,
        max_questions=2,
    )

    # Answer the first question; the interview should continue.
    first_response = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={"answer": "My first answer."},
    )

    assert first_response.status_code == 200
    assert first_response.json()["session_status"] == "in_progress"
    assert first_response.json()["next_question"] is not None

    # Answer the second (final) question.
    second_response = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={"answer": "My final answer."},
    )

    assert second_response.status_code == 200
    assert second_response.json()["session_status"] == "completed"
    assert second_response.json()["next_question"] is None

    # A completed interview must reject any further answer.
    third_response = authenticated_client.post(
        f"/api/v1/interviews/{session_id}/answers",
        json={"answer": "An extra answer."},
    )

    assert third_response.status_code == 409
    assert (
        third_response.json()["detail"]
        == "This interview has already been completed."
    )

    # Verify that the rejected request changed nothing.
    assert_interview_answer_remains_saved(
        session_id,
        expected_status="completed",
        expected_answers=[
            "My first answer.",
            "My final answer.",
        ],
    )