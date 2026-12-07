import re

from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)


# =========================================================
# Shared types
# =========================================================

Difficulty = Literal[
    "junior",
    "intermediate",
    "advanced",
]

InterviewFocus = Literal[
    "code",
    "python",
    "backend",
    "architecture",
    "testing",
    "mixed",
]


# =========================================================
# Repository and interview request schemas
# =========================================================

class InterviewPreviewRequest(BaseModel):
    github_url: str

    difficulty: Difficulty = "intermediate"

    focus: InterviewFocus = "mixed"

    @field_validator("github_url")
    @classmethod
    def validate_github_url(cls, value: str) -> str:
        value = value.strip()

        try:
            parsed = urlsplit(value)
        except ValueError as exc:
            raise ValueError(
                "Invalid GitHub repository URL."
            ) from exc

        if (
            parsed.scheme.lower() != "https"
            or parsed.netloc.lower() != "github.com"
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            raise ValueError(
                "Provide a plain HTTPS GitHub repository URL."
            )

        parts = parsed.path.strip("/").split("/")

        if len(parts) != 2 or not all(parts):
            raise ValueError(
                "URL must have the format "
                "https://github.com/owner/repository."
            )

        owner, repo_name = parts

        if not re.fullmatch(
            r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?",
            owner,
        ):
            raise ValueError("Invalid GitHub owner name.")

        if repo_name.lower().endswith(".git"):
            repo_name = repo_name[:-4]

        if (
            not re.fullmatch(
                r"[A-Za-z0-9_.-]{1,100}",
                repo_name,
            )
            or repo_name in {".", ".."}
        ):
            raise ValueError("Invalid repository name.")

        return (
            f"https://github.com/{owner.lower()}/"
            f"{repo_name.lower()}"
        )


class InterviewStartRequest(InterviewPreviewRequest):
    max_questions: int = Field(
        default=5,
        ge=2,
        le=10,
    )


class AnswerSubmissionRequest(BaseModel):
    answer: str | None = Field(
        default=None,
        min_length=1,
        max_length=12000,
    )

    @field_validator("answer")
    @classmethod
    def validate_answer(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()

        if not value:
            raise ValueError("Answer cannot be empty.")

        return value


# =========================================================
# Evidence schemas
# =========================================================

class InterviewEvidence(BaseModel):
    path: str
    symbol: str
    start_line: int
    end_line: int
    excerpt: str


# =========================================================
# Preview response
# =========================================================

class InterviewPreviewResponse(BaseModel):
    repository_url: str
    default_branch: str
    commit_sha: str
    files_analyzed: int
    tree_truncated: bool

    difficulty: Difficulty
    focus: InterviewFocus

    question: str = Field(min_length=10)
    focus_area: str

    evidence: InterviewEvidence


# =========================================================
# Answer evaluation and rubric
# =========================================================

class AnswerRubric(BaseModel):
    technical_correctness: int = Field(ge=0, le=5)
    reasoning: int = Field(ge=0, le=5)
    code_specificity: int = Field(ge=0, le=5)
    tradeoff_awareness: int = Field(ge=0, le=5)


class AnswerEvaluation(BaseModel):
    rubric: AnswerRubric

    strengths: list[str]

    gaps: list[str]

    feedback: str = Field(min_length=5)

    next_question: str | None = None

    next_focus_area: str | None = None


# =========================================================
# Interview question response
# =========================================================

class InterviewQuestionResponse(BaseModel):
    turn_id: int
    turn_number: int

    question: str
    focus_area: str

    evidence: InterviewEvidence


# =========================================================
# Interview session responses
# =========================================================

class InterviewStartResponse(BaseModel):
    session_id: int

    repository_url: str
    commit_sha: str

    difficulty: Difficulty
    focus: InterviewFocus

    status: Literal["in_progress", "completed"]

    max_questions: int

    current_question: InterviewQuestionResponse


class InterviewAnswerResponse(BaseModel):
    session_id: int

    evaluated_turn_number: int

    score: int = Field(ge=0, le=5)

    rubric: AnswerRubric

    strengths: list[str]
    gaps: list[str]

    feedback: str

    session_status: Literal["in_progress", "completed"]

    questions_answered: int
    max_questions: int

    next_question: InterviewQuestionResponse | None


class InterviewSessionStateResponse(BaseModel):
    session_id: int

    repository_url: str
    commit_sha: str

    difficulty: Difficulty
    focus: InterviewFocus

    status: Literal["in_progress", "completed"]

    max_questions: int
    questions_answered: int

    current_question: InterviewQuestionResponse | None

    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(
        from_attributes=True,
    )


# =========================================================
# Personalized study plan schemas
# =========================================================

class StudyPlanItem(BaseModel):
    priority: Literal["high", "medium", "low"]

    topic: str = Field(
        min_length=2,
        max_length=200,
    )

    reason: str = Field(
        min_length=5,
        max_length=1000,
    )

    learning_actions: list[str] = Field(
        min_length=1,
        max_length=5,
    )

    practice_task: str = Field(
        min_length=5,
        max_length=1500,
    )

    success_criterion: str = Field(
        min_length=5,
        max_length=1000,
    )


class StudyReportContent(BaseModel):
    summary: str = Field(
        min_length=20,
        max_length=3000,
    )

    strengths: list[str] = Field(
        max_length=10,
    )

    development_areas: list[str] = Field(
        max_length=10,
    )

    study_plan: list[StudyPlanItem] = Field(
        min_length=1,
        max_length=5,
    )

    evaluation_limitations: str = Field(
        min_length=10,
        max_length=2000,
    )


# =========================================================
# Report scoring schemas
# =========================================================

class RubricAverages(BaseModel):
    technical_correctness: float = Field(
        ge=0,
        le=5,
    )

    reasoning: float = Field(
        ge=0,
        le=5,
    )

    code_specificity: float = Field(
        ge=0,
        le=5,
    )

    tradeoff_awareness: float = Field(
        ge=0,
        le=5,
    )


class InterviewReportResponse(BaseModel):
    session_id: int

    repository_url: str
    commit_sha: str

    questions_answered: int

    overall_score: float = Field(
        ge=0,
        le=5,
    )

    rubric_averages: RubricAverages

    summary: str

    strengths: list[str]

    development_areas: list[str]

    study_plan: list[StudyPlanItem]

    evaluation_limitations: str

    report_generated_at: datetime