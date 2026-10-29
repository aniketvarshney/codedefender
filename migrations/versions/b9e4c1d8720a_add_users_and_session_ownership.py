"""Add users and interview session ownership."""

from alembic import op
import sqlalchemy as sa


revision = "b9e4c1d8720a"
down_revision = "f4cbb1f3cc26"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Create the users table required by authentication.
    op.create_table(
        "users",
        sa.Column(
            "id",
            sa.Integer(),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "email",
            sa.String(length=255),
            nullable=False,
        ),
        sa.Column(
            "hashed_password",
            sa.String(length=255),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "email",
            name="uq_users_email",
        ),
    )

    # 2. Add an optional owner to existing interview sessions.
    # Existing sessions remain intact with user_id = NULL.
    op.add_column(
        "interview_sessions",
        sa.Column(
            "user_id",
            sa.Integer(),
            nullable=True,
        ),
    )

    # 3. Enforce ownership references for new sessions.
    op.create_foreign_key(
        "fk_interview_sessions_user_id_users",
        "interview_sessions",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # 4. Make ownership queries more efficient.
    op.create_index(
        "ix_interview_sessions_user_id",
        "interview_sessions",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    # Reverse the schema changes if a rollback is needed.
    op.drop_index(
        "ix_interview_sessions_user_id",
        table_name="interview_sessions",
    )

    op.drop_constraint(
        "fk_interview_sessions_user_id_users",
        "interview_sessions",
        type_="foreignkey",
    )

    op.drop_column(
        "interview_sessions",
        "user_id",
    )

    op.drop_table("users")