from datetime import datetime
from sqlalchemy import DateTime, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base

class Repository(Base):
    __tablename__ = "repositories"

    __table_args__ = (
        UniqueConstraint(
            "github_url",
            name="uq_repositories_github_url",
        ),
    )
    id: Mapped[int] = mapped_column(
        primary_key=True,
    )
    owner: Mapped[str] = mapped_column(
        String(39),
        nullable=False,
    )
    repo_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    github_url: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )