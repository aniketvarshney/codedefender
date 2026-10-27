from datetime import datetime

from pydantic import BaseModel


class InterviewHistoryItem(BaseModel):
    session_id: int

    repository_url: str
    owner: str
    repo_name: str
    commit_sha: str

    difficulty: str
    focus: str
    status: str
    max_questions: int

    questions_answered: int
    report_available: bool

    created_at: datetime
    updated_at: datetime


class InterviewHistoryResponse(BaseModel):
    items: list[InterviewHistoryItem]

    page: int
    page_size: int
    total: int
    total_pages: int