import re
from urllib.parse import urlsplit
from typing import Literal
from pydantic import BaseModel, Field, field_validator


Difficulty = Literal[
    "junior",
    "intermediate",
    "advanced",
]

InterviewFocus = Literal[
    "python",
    "backend",
    "architecture",
    "testing",
    "mixed",
]


class InterviewPreviewRequest(BaseModel):
    github_url: str

    difficulty: Difficulty = "intermediate"

    focus: InterviewFocus = "mixed"

    @field_validator("github_url")
    @classmethod
    def validate_github_url(cls, value: str) -> str:
        value = value.strip()

        parsed = urlsplit(value)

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


class InterviewEvidence(BaseModel):
    path: str
    symbol: str
    start_line: int
    end_line: int
    excerpt: str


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