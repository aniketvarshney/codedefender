import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app.core.config import settings
from app.services.answer_evaluator import (
    AnswerEvaluatorConfigurationError,
    AnswerEvaluatorError,
    evaluate_answer,
)


@pytest.fixture(autouse=True)
def configured_llm(monkeypatch):
    """Prevent tests from depending on real API credentials."""
    monkeypatch.setattr(
        settings,
        "groq_api_key",
        "test-only-key",
    )


def valid_evaluation():
    """Return a valid response matching the evaluation schema."""
    return {
        "rubric": {
            "technical_correctness": 4,
            "reasoning": 4,
            "code_specificity": 3,
            "tradeoff_awareness": 3,
        },
        "strengths": [
            "Correctly explained the function's return value."
        ],
        "gaps": [
            "Could discuss relevant edge cases."
        ],
        "feedback": (
            "The explanation is technically correct, "
            "but it could address edge cases more clearly."
        ),
    }


def make_response(body, status_code=200):
    return httpx.Response(
        status_code,
        json=body,
        request=httpx.Request(
            "POST",
            "https://api.groq.com/openai/v1/chat/completions",
        ),
    )


def make_content_response(content):
    return make_response(
        {
            "choices": [
                {
                    "message": {
                        "content": content,
                    }
                }
            ]
        }
    )


def install_mock(monkeypatch, response):
    mocked_request = AsyncMock(return_value=response)

    monkeypatch.setattr(
        "app.services.answer_evaluator.post_chat_completion",
        mocked_request,
    )

    return mocked_request


def run_evaluation(generate_follow_up=False):
    return asyncio.run(
        evaluate_answer(
            question="What does this function return?",
            answer="It returns True.",
            evidence_path="app/main.py",
            evidence_excerpt=(
                "def main():\n"
                "    return True"
            ),
            difficulty="intermediate",
            focus="mixed",
            generate_follow_up=generate_follow_up,
        )
    )


def test_missing_api_key_raises_configuration_error(
    monkeypatch,
):
    monkeypatch.setattr(settings, "groq_api_key", "")

    mocked_request = AsyncMock()

    monkeypatch.setattr(
        "app.services.answer_evaluator.post_chat_completion",
        mocked_request,
    )

    with pytest.raises(
        AnswerEvaluatorConfigurationError,
        match="GROQ_API_KEY",
    ):
        run_evaluation()

    mocked_request.assert_not_awaited()


@pytest.mark.parametrize("status_code", [400, 429, 500, 503])
def test_provider_http_error_raises_evaluator_error(
    monkeypatch,
    status_code,
):
    mocked_request = install_mock(
        monkeypatch,
        make_response(
            {"error": {"message": "Provider failure"}},
            status_code=status_code,
        ),
    )

    with pytest.raises(
        AnswerEvaluatorError,
        match=f"HTTP {status_code}",
    ):
        run_evaluation()

    mocked_request.assert_awaited_once()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"choices": []},
        {"choices": [{"message": {}}]},
    ],
)
def test_malformed_provider_envelope_is_rejected(
    monkeypatch,
    body,
):
    install_mock(monkeypatch, make_response(body))

    with pytest.raises(
        AnswerEvaluatorError,
        match="invalid response format",
    ):
        run_evaluation()


def test_provider_invalid_json_is_rejected(monkeypatch):
    response = httpx.Response(
        200,
        content=b"{this is not valid JSON",
        request=httpx.Request(
            "POST",
            "https://api.groq.com/openai/v1/chat/completions",
        ),
    )

    install_mock(monkeypatch, response)

    with pytest.raises(
        AnswerEvaluatorError,
        match="invalid response format",
    ):
        run_evaluation()


def test_non_string_content_is_rejected(monkeypatch):
    install_mock(
        monkeypatch,
        make_response(
            {
                "choices": [
                    {
                        "message": {
                            "content": {"unexpected": "object"}
                        }
                    }
                ]
            }
        ),
    )

    with pytest.raises(
        AnswerEvaluatorError,
        match="unsupported response format",
    ):
        run_evaluation()


def test_invalid_evaluation_json_is_rejected(monkeypatch):
    install_mock(
        monkeypatch,
        make_content_response('{"rubric": '),
    )

    with pytest.raises(
        AnswerEvaluatorError,
        match="invalid JSON",
    ):
        run_evaluation()


@pytest.mark.parametrize(
    "content",
    [
        "[]",
        '"just a string"',
        "null",
    ],
)
def test_non_object_evaluation_json_is_rejected(
    monkeypatch,
    content,
):
    install_mock(
        monkeypatch,
        make_content_response(content),
    )

    with pytest.raises(
        AnswerEvaluatorError,
        match="JSON object",
    ):
        run_evaluation()


def test_invalid_rubric_score_is_rejected(monkeypatch):
    payload = valid_evaluation()
    payload["rubric"]["technical_correctness"] = 6

    install_mock(
        monkeypatch,
        make_content_response(json.dumps(payload)),
    )

    with pytest.raises(
        AnswerEvaluatorError,
        match="invalid answer evaluation",
    ):
        run_evaluation()


def test_missing_follow_up_question_is_rejected(
    monkeypatch,
):
    payload = valid_evaluation()

    install_mock(
        monkeypatch,
        make_content_response(json.dumps(payload)),
    )

    with pytest.raises(
        AnswerEvaluatorError,
        match="valid follow-up question",
    ):
        run_evaluation(generate_follow_up=True)


def test_missing_follow_up_focus_area_is_rejected(
    monkeypatch,
):
    payload = valid_evaluation()
    payload["next_question"] = (
        "How would you test this behavior in production?"
    )

    install_mock(
        monkeypatch,
        make_content_response(json.dumps(payload)),
    )

    with pytest.raises(
        AnswerEvaluatorError,
        match="valid follow-up focus area",
    ):
        run_evaluation(generate_follow_up=True)


def test_excessively_long_follow_up_is_rejected(
    monkeypatch,
):
    payload = valid_evaluation()
    payload["next_question"] = " ".join(
        ["question"] * 51
    )
    payload["next_focus_area"] = "Testing"

    install_mock(
        monkeypatch,
        make_content_response(json.dumps(payload)),
    )

    with pytest.raises(
        AnswerEvaluatorError,
        match="excessively long",
    ):
        run_evaluation(generate_follow_up=True)


def test_valid_evaluation_without_follow_up(
    monkeypatch,
):
    payload = valid_evaluation()

    # The evaluator must discard follow-up fields when
    # the caller did not request another question.
    payload["next_question"] = (
        "How would you test this behavior?"
    )
    payload["next_focus_area"] = "Testing"

    mocked_request = install_mock(
        monkeypatch,
        make_content_response(json.dumps(payload)),
    )

    result = run_evaluation(generate_follow_up=False)

    assert result.rubric.technical_correctness == 4
    assert result.strengths == payload["strengths"]
    assert result.gaps == payload["gaps"]
    assert result.feedback == payload["feedback"]
    assert result.next_question is None
    assert result.next_focus_area is None

    mocked_request.assert_awaited_once()


def test_valid_evaluation_with_follow_up(
    monkeypatch,
):
    payload = valid_evaluation()
    payload["next_question"] = (
        "How would you test this behavior in production? "
    )
    payload["next_focus_area"] = " Testing "

    install_mock(
        monkeypatch,
        make_content_response(json.dumps(payload)),
    )

    result = run_evaluation(generate_follow_up=True)

    assert result.next_question == (
        "How would you test this behavior in production?"
    )
    assert result.next_focus_area == "Testing"
    assert 0 <= result.rubric.reasoning <= 5
