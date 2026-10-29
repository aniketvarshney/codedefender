import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app.core.config import settings
from app.services.report_generator import (
    ReportGenerationError,
    generate_study_report,
)


@pytest.fixture(autouse=True)
def configured_llm(monkeypatch):
    """Use a fake key so tests never call the real provider."""
    monkeypatch.setattr(
        settings,
        "groq_api_key",
        "test-only-key",
    )


def valid_report():
    """Return a report that satisfies the existing schema."""
    return {
        "summary": (
            "The candidate demonstrates a good understanding "
            "of Python fundamentals but needs more practice "
            "with robust input validation."
        ),
        "strengths": [
            "Explains basic control flow accurately."
        ],
        "development_areas": [
            "Needs stronger reasoning about error handling."
        ],
        "study_plan": [
            {
                "priority": "high",
                "topic": "Python exception handling",
                "reason": (
                    "The interview exposed gaps in handling "
                    "invalid input and missing values."
                ),
                "learning_actions": [
                    "Review Python exception types.",
                    "Practice writing validation checks.",
                ],
                "practice_task": (
                    "Implement a function that validates inputs "
                    "and handles invalid values safely."
                ),
                "success_criterion": (
                    "Tests pass for valid input, missing values, "
                    "and invalid input types."
                ),
            }
        ],
        "evaluation_limitations": (
            "The report is based on automated evaluation and "
            "has not been independently reviewed by a human."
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
        "app.services.report_generator.post_chat_completion",
        mocked_request,
    )

    return mocked_request


def run_report():
    """Run report generation using representative interview data."""
    return asyncio.run(
        generate_study_report(
            turns=[
                {
                    "question": "What does the function return?",
                    "answer": "It returns True.",
                    "score": 4,
                    "feedback": "Correct explanation.",
                    "strengths": ["Understands the return value."],
                    "gaps": ["Could discuss edge cases."],
                }
            ],
            difficulty="intermediate",
            focus="mixed",
            overall_score=4.0,
            rubric_averages={
                "technical_correctness": 4.0,
                "reasoning": 3.5,
                "code_specificity": 3.0,
                "tradeoff_awareness": 3.0,
            },
        )
    )


def test_missing_api_key_fails_without_provider_request(
    monkeypatch,
):
    monkeypatch.setattr(settings, "groq_api_key", "")

    mocked_request = AsyncMock()

    monkeypatch.setattr(
        "app.services.report_generator.post_chat_completion",
        mocked_request,
    )

    with pytest.raises(
        ReportGenerationError,
        match="GROQ_API_KEY",
    ):
        run_report()

    mocked_request.assert_not_awaited()


@pytest.mark.parametrize(
    "status_code",
    [400, 429, 500, 503],
)
def test_provider_http_errors_are_handled(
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
        ReportGenerationError,
        match=f"HTTP {status_code}",
    ):
        run_report()

    mocked_request.assert_awaited_once()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"choices": []},
        {"choices": [{"message": {}}]},
    ],
)
def test_malformed_provider_response_is_rejected(
    monkeypatch,
    body,
):
    install_mock(monkeypatch, make_response(body))

    with pytest.raises(
        ReportGenerationError,
        match="invalid response format",
    ):
        run_report()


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
        ReportGenerationError,
        match="invalid response format",
    ):
        run_report()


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
        ReportGenerationError,
        match="unsupported response format",
    ):
        run_report()


def test_invalid_report_json_is_rejected(monkeypatch):
    install_mock(
        monkeypatch,
        make_content_response('{"summary": '),
    )

    with pytest.raises(
        ReportGenerationError,
        match="invalid JSON",
    ):
        run_report()


@pytest.mark.parametrize(
    "content",
    [
        "[]",
        '"a plain string"',
        "null",
    ],
)
def test_non_object_report_json_is_rejected(
    monkeypatch,
    content,
):
    install_mock(
        monkeypatch,
        make_content_response(content),
    )

    with pytest.raises(
        ReportGenerationError,
        match="JSON object",
    ):
        run_report()


def test_missing_required_report_field_is_rejected(
    monkeypatch,
):
    payload = valid_report()
    del payload["evaluation_limitations"]

    install_mock(
        monkeypatch,
        make_content_response(json.dumps(payload)),
    )

    with pytest.raises(
        ReportGenerationError,
        match="invalid study report",
    ):
        run_report()


def test_invalid_study_plan_priority_is_rejected(
    monkeypatch,
):
    payload = valid_report()
    payload["study_plan"][0]["priority"] = "urgent"

    install_mock(
        monkeypatch,
        make_content_response(json.dumps(payload)),
    )

    with pytest.raises(
        ReportGenerationError,
        match="invalid study report",
    ):
        run_report()


def test_valid_report_is_returned(monkeypatch):
    payload = valid_report()

    mocked_request = install_mock(
        monkeypatch,
        make_content_response(json.dumps(payload)),
    )

    report = run_report()

    assert report.summary == payload["summary"]
    assert report.strengths == payload["strengths"]
    assert report.development_areas == (
        payload["development_areas"]
    )
    assert report.study_plan[0].priority == "high"
    assert report.study_plan[0].topic == (
        "Python exception handling"
    )
    assert report.evaluation_limitations == (
        payload["evaluation_limitations"]
    )

    mocked_request.assert_awaited_once()


def test_markdown_fenced_json_is_accepted(monkeypatch):
    payload = valid_report()
    content = (
        "```json\n"
        + json.dumps(payload)
        + "\n```"
    )

    install_mock(
        monkeypatch,
        make_content_response(content),
    )

    report = run_report()

    assert report.summary == payload["summary"]
    assert len(report.study_plan) == 1
