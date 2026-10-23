import pytest

from app.schemas.interview import StudyReportContent
from app.services.report_generator import (
    generate_study_report,
)


def test_study_report_schema_accepts_valid_report() -> None:
    report = StudyReportContent(
        summary=(
            "The candidate demonstrates a good understanding of "
            "basic Python control flow but needs more practice "
            "with input validation."
        ),
        strengths=[
            "Understands loops and accumulation.",
        ],
        development_areas=[
            "Needs stronger reasoning about missing dictionary keys.",
        ],
        study_plan=[
            {
                "priority": "high",
                "topic": "Python exception handling",
                "reason": (
                    "The interview exposed uncertainty about "
                    "missing dictionary keys."
                ),
                "learning_actions": [
                    "Review KeyError and ValueError.",
                    "Practice writing input-validation checks.",
                ],
                "practice_task": (
                    "Implement a safe price aggregation function "
                    "with explicit validation."
                ),
                "success_criterion": (
                    "All tests pass for missing keys, invalid values, "
                    "and empty collections."
                ),
            },
        ],
        evaluation_limitations=(
            "Scores were produced by an LLM and have not been "
            "independently verified by multiple human reviewers."
        ),
    )

    assert report.study_plan[0].priority == "high"
    assert report.strengths
    assert report.development_areas