from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class InterviewSession(Base):
    __tablename__ = "interview_sessions"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    repository_url: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    owner: Mapped[str] = mapped_column(
        String(39),
        nullable=False,
    )

    repo_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    commit_sha: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    difficulty: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    focus: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    max_questions: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="in_progress",
        server_default=text("'in_progress'"),
    )

    question_pool: Mapped[list[dict] | None] = mapped_column(
        JSON,
        nullable=True,
    )

    # Cached final report, stored as JSON.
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
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    turns: Mapped[list[InterviewTurn]] = relationship(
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
            name="uq_interview_turn_session_number",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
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
        String(200),
        nullable=False,
    )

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
        server_default=func.now(),
        nullable=False,
    )

    answered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    session: Mapped[InterviewSession] = relationship(
        back_populates="turns",
    )