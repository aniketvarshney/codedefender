import re
from urllib.parse import urlsplit
from pydantic import BaseModel,ConfigDict,field_validator
from datetime import datetime

class RepositoryCreate(BaseModel):
    github_url: str
    @field_validator("github_url")
    @classmethod
    def validate_and_normalize_github_url(cls, value: str) -> str:
        value = value.strip()

        try:
            parsed = urlsplit(value)
        except ValueError as exc:
            raise ValueError("Invalid GitHub repository URL.") from exc

        if (
            parsed.scheme.lower() != "https"
            or parsed.netloc.lower() != "github.com"
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "Use an HTTPS URL from github.com."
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
            not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", repo_name)
            or repo_name in {".", ".."}
        ):
            raise ValueError("Invalid repository name.")

        # GitHub repository URLs are normalized to avoid
        # case and trailing ".git" variants creating duplicates.
        return (
            f"https://github.com/{owner.lower()}/"
            f"{repo_name.lower()}"
        )


class RepositoryRead(BaseModel):
    id: int
    owner: str
    repo_name: str
    github_url: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)