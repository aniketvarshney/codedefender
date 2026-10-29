from types import SimpleNamespace

from app.models.interview import InterviewSession, InterviewTurn
from app.schemas.interview import (
    AnswerEvaluation,
    AnswerRubric,
    StudyReportContent,
)
from app.services.question_generator import CodeEvidence
from conftest import TestingSessionLocal


def test_authenticated_interview_lifecycle(
    client,
    monkeypatch,
):
    # -----------------------------------------------------
    # 1. Register and authenticate a real test user.
    # -----------------------------------------------------

    email = "end.to.end@example.com"
    password = "end-to-end-test-password"

    registration = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password},
    )
    assert registration.status_code == 201, registration.text

    user_id = registration.json()["id"]

    login = client.post(
        "/api/v1/auth/token",
        data={"username": email, "password": password},
    )
    assert login.status_code == 200, login.text

    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # -----------------------------------------------------
    # 2. Mock GitHub and LLM dependencies.
    # -----------------------------------------------------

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
    ]

    async def fake_fetch_repository_source(github_url):
        return repository

    def fake_select_code_candidates(
        repository_source,
        max_candidates=10,
    ):
        return candidates[:max_candidates]

    async def fake_generate_first_question(**kwargs):
        evidence = kwargs["evidence"]
        return {
            "question": f"Explain the implementation of {evidence.symbol}.",
            "focus_area": "Code understanding",
        }

    async def fake_generate_question_for_evidence(**kwargs):
        evidence = kwargs["evidence"]
        return {
            "question": (
                f"How would you test the behavior of {evidence.symbol}?"
            ),
            "focus_area": "Testing",
        }

    async def fake_evaluate_answer(**kwargs):
        return AnswerEvaluation(
            rubric=AnswerRubric(
                technical_correctness=4,
                reasoning=4,
                code_specificity=3,
                tradeoff_awareness=3,
            ),
            strengths=["Explains the implementation accurately."],
            gaps=["Could discuss additional edge cases."],
            feedback=(
                "The answer is technically sound but could address "
                "additional edge cases."
            ),
            next_question=None,
            next_focus_area=None,
        )

    report_calls = []

    async def fake_generate_study_report(**kwargs):
        report_calls.append(kwargs)

        return StudyReportContent(
            summary=(
                "The candidate demonstrates a solid understanding "
                "of the implementation and needs further practice "
                "with edge cases and testing."
            ),
            strengths=[
                "Explains core implementation behavior."
            ],
            development_areas=[
                "Needs deeper edge-case analysis."
            ],
            study_plan=[
                {
                    "priority": "high",
                    "topic": "Python testing and validation",
                    "reason": (
                        "The interview identified an opportunity "
                        "to improve edge-case reasoning."
                    ),
                    "learning_actions": [
                        "Review pytest fundamentals.",
                        "Practice writing boundary tests.",
                    ],
                    "practice_task": (
                        "Write tests for missing keys and invalid "
                        "values in a price calculation function."
                    ),
                    "success_criterion": (
                        "All valid and invalid input cases pass."
                    ),
                }
            ],
            evaluation_limitations=(
                "This report uses automated scores and has not "
                "been independently reviewed by a human."
            ),
        )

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
        "app.api.interviews.generate_question_for_evidence",
        fake_generate_question_for_evidence,
    )
    monkeypatch.setattr(
        "app.api.interviews.evaluate_answer",
        fake_evaluate_answer,
    )
    monkeypatch.setattr(
        "app.api.interviews.generate_study_report",
        fake_generate_study_report,
    )

    # -----------------------------------------------------
    # 3. Start an authenticated interview.
    # -----------------------------------------------------

    start = client.post(
        "/api/v1/interviews/start",
        headers=headers,
        json={
            "github_url": "https://github.com/example/sample-project",
            "difficulty": "intermediate",
            "focus": "python",
            "max_questions": 2,
        },
    )

    assert start.status_code == 201, start.text
    start_data = start.json()
    session_id = start_data["session_id"]

    assert start_data["status"] == "in_progress"
    assert start_data["max_questions"] == 2
    assert (
        start_data["current_question"]["evidence"]["symbol"]
        == "calculate_total"
    )

    # -----------------------------------------------------
    # 4. Submit the first answer and advance the interview.
    # -----------------------------------------------------

    first_answer = client.post(
        f"/api/v1/interviews/{session_id}/answers",
        headers=headers,
        json={
            "answer": (
                "The function adds the prices of all items. "
                "It should account for missing price keys."
            ),
        },
    )

    assert first_answer.status_code == 200, first_answer.text
    first_data = first_answer.json()

    assert first_data["session_status"] == "in_progress"
    assert first_data["next_question"] is not None
    assert first_data["questions_answered"] == 1

    # -----------------------------------------------------
    # 5. Submit the final answer and complete the interview.
    # -----------------------------------------------------

    second_answer = client.post(
        f"/api/v1/interviews/{session_id}/answers",
        headers=headers,
        json={
            "answer": (
                "I would test normal inputs, missing price keys, "
                "invalid values, and empty collections."
            ),
        },
    )

    assert second_answer.status_code == 200, second_answer.text
    second_data = second_answer.json()

    assert second_data["session_status"] == "completed"
    assert second_data["next_question"] is None
    assert second_data["questions_answered"] == 2

    # -----------------------------------------------------
    # 6. Generate and persist the study report.
    # -----------------------------------------------------

    first_report = client.post(
        f"/api/v1/interviews/{session_id}/report",
        headers=headers,
    )

    assert first_report.status_code == 200, first_report.text
    first_report_data = first_report.json()

    assert first_report_data["session_id"] == session_id
    assert first_report_data["questions_answered"] == 2
    assert first_report_data["overall_score"] == 4.0
    assert first_report_data["study_plan"][0]["topic"] == (
        "Python testing and validation"
    )
    assert len(report_calls) == 1

    # -----------------------------------------------------
    # 7. Verify cached reports are reused.
    # -----------------------------------------------------

    second_report = client.post(
        f"/api/v1/interviews/{session_id}/report",
        headers=headers,
    )

    assert second_report.status_code == 200
    assert second_report.json() == first_report_data
    assert len(report_calls) == 1

    # -----------------------------------------------------
    # 8. Verify persisted interview state.
    # -----------------------------------------------------

    with TestingSessionLocal() as db:
        session = db.get(InterviewSession, session_id)

        turns = (
            db.query(InterviewTurn)
            .filter_by(session_id=session_id)
            .order_by(InterviewTurn.turn_number)
            .all()
        )

        assert session is not None
        assert session.user_id == user_id
        assert session.status == "completed"
        assert session.report is not None
        assert session.report_generated_at is not None

        assert len(turns) == 2
        assert turns[0].answer is not None
        assert turns[1].answer is not None
        assert turns[0].score is not None
        assert turns[1].score is not None
