import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from app.core.config import settings

from app.services.question_generator import (
    CodeEvidence,
    LLMServiceError,
    generate_question_for_evidence,
)

from app.services.answer_evaluator import (
    AnswerEvaluatorError,
    evaluate_answer,
)

from app.services.report_generator import (
    ReportGenerationError,
    generate_study_report,
)


@pytest.fixture
def configured_llm(monkeypatch):
    """Use a fake API key so tests never depend on real credentials."""
    monkeypatch.setattr(
        settings,
        "groq_api_key",
        "test-only-key",
    )


NETWORK_FAILURES = [
    (
        "timeout",
        "The LLM provider request timed out.",
    ),
    (
        "connection",
        "Unable to connect to the LLM provider.",
    ),
]


def make_network_error(error_type: str):
    if error_type == "timeout":
        return httpx.ReadTimeout("simulated timeout")

    return httpx.ConnectError("simulated connection failure")


@pytest.mark.parametrize(
    ("error_type", "expected_message"),
    NETWORK_FAILURES,
)
def test_question_generator_translates_network_errors(
    monkeypatch,
    configured_llm,
    error_type,
    expected_message,
):
    mocked_request = AsyncMock(
        side_effect=make_network_error(error_type)
    )

    monkeypatch.setattr(
        "app.services.question_generator.post_chat_completion",
        mocked_request,
    )

    evidence = CodeEvidence(
        path="app/main.py",
        symbol="main",
        start_line=1,
        end_line=3,
        excerpt="def main():\n    return True",
    )

    async def run():
        return await generate_question_for_evidence(
            owner="example",
            repo_name="demo",
            evidence=evidence,
            difficulty="medium",
            focus="general",
        )

    with pytest.raises(LLMServiceError) as exc_info:
        asyncio.run(run())

    assert expected_message in str(exc_info.value)
    mocked_request.assert_awaited_once()


@pytest.mark.parametrize(
    ("error_type", "expected_message"),
    NETWORK_FAILURES,
)
def test_answer_evaluator_translates_network_errors(
    monkeypatch,
    configured_llm,
    error_type,
    expected_message,
):
    mocked_request = AsyncMock(
        side_effect=make_network_error(error_type)
    )

    monkeypatch.setattr(
        "app.services.answer_evaluator.post_chat_completion",
        mocked_request,
    )

    async def run():
        return await evaluate_answer(
            question="What does this function return?",
            answer="It returns True.",
            evidence_path="app/main.py",
            evidence_excerpt="def main():\n    return True",
            difficulty="medium",
            focus="general",
            generate_follow_up=False,
        )

    with pytest.raises(AnswerEvaluatorError) as exc_info:
        asyncio.run(run())

    assert expected_message in str(exc_info.value)
    mocked_request.assert_awaited_once()


@pytest.mark.parametrize(
    ("error_type", "expected_message"),
    NETWORK_FAILURES,
)
def test_report_generator_translates_network_errors(
    monkeypatch,
    configured_llm,
    error_type,
    expected_message,
):
    mocked_request = AsyncMock(
        side_effect=make_network_error(error_type)
    )

    monkeypatch.setattr(
        "app.services.report_generator.post_chat_completion",
        mocked_request,
    )

    async def run():
        return await generate_study_report(
            turns=[
                {
                    "question": "What does the function return?",
                    "answer": "It returns True.",
                    "score": 3,
                }
            ],
            difficulty="medium",
            focus="general",
            overall_score=3.0,
            rubric_averages={
                "technical_correctness": 3.0,
                "reasoning": 3.0,
                "code_specificity": 3.0,
                "tradeoff_awareness": 3.0,
            },
        )

    with pytest.raises(ReportGenerationError) as exc_info:
        asyncio.run(run())

    assert expected_message in str(exc_info.value)
    mocked_request.assert_awaited_once()