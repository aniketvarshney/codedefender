from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class InterviewSession(Base):
    __tablename__ = "interview_sessions"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    # Nullable for backward compatibility with existing sessions.
    # New sessions must always belong to an authenticated user.
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    repository_url: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    owner: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    repo_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    commit_sha: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )

    difficulty: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    focus: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    max_questions: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default="in_progress",
        nullable=False,
        index=True,
    )

    # Stores the candidate functions/classes used for later questions.
    question_pool: Mapped[list[dict] | None] = mapped_column(
        JSON,
        nullable=True,
    )

    # Stores the generated report so it can be reused without another LLM call.
    report: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
    )

    report_generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # User who owns this interview.
    user: Mapped["User | None"] = relationship(
        "User",
        back_populates="sessions",
    )

    # Questions and answers belonging to this interview.
    turns: Mapped[list["InterviewTurn"]] = relationship(
        "InterviewTurn",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="InterviewTurn.turn_number",
    )


class InterviewTurn(Base):
    __tablename__ = "interview_turns"

    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "turn_number",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    session_id: Mapped[int] = mapped_column(
        ForeignKey(
            "interview_sessions.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    turn_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    question: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    focus_area: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    # Code evidence supporting the generated question.
    evidence_path: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    evidence_symbol: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    evidence_start_line: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    evidence_end_line: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    evidence_excerpt: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    # These fields remain NULL until the candidate submits an answer.
    answer: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    score: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    rubric: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
    )

    strengths: Mapped[list | None] = mapped_column(
        JSON,
        nullable=True,
    )

    gaps: Mapped[list | None] = mapped_column(
        JSON,
        nullable=True,
    )

    feedback: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    answered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    session: Mapped["InterviewSession"] = relationship(
        "InterviewSession",
        back_populates="turns",
    )