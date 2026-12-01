"""add review table and candidate locking/decision fields

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-01 14:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: str | Sequence[str] | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("candidates", sa.Column("locked_by_user_id", sa.Integer(), nullable=True))
    op.add_column(
        "candidates", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "candidates",
        sa.Column("needs_investigation", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("candidates", sa.Column("decision_source", sa.String(length=32), nullable=True))
    op.add_column("candidates", sa.Column("rejection_reason", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_candidates_locked_by_user",
        "candidates",
        "users",
        ["locked_by_user_id"],
        ["id"],
    )
    op.create_index(
        op.f("ix_candidates_locked_by_user_id"), "candidates", ["locked_by_user_id"]
    )
    op.create_index(
        op.f("ix_candidates_needs_investigation"), "candidates", ["needs_investigation"]
    )

    op.create_table(
        "reviews",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("candidate_id", sa.BigInteger(), nullable=False),
        sa.Column("reviewer_user_id", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(length=24), nullable=False),
        sa.Column("decision_source", sa.String(length=32), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=False),
        sa.Column("to_status", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidates.id"]),
        sa.ForeignKeyConstraint(["reviewer_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_reviews_candidate_id"), "reviews", ["candidate_id"])
    op.create_index(op.f("ix_reviews_reviewer_user_id"), "reviews", ["reviewer_user_id"])
    op.create_index(op.f("ix_reviews_decision"), "reviews", ["decision"])
    op.create_index(op.f("ix_reviews_created_at"), "reviews", ["created_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_reviews_created_at"), table_name="reviews")
    op.drop_index(op.f("ix_reviews_decision"), table_name="reviews")
    op.drop_index(op.f("ix_reviews_reviewer_user_id"), table_name="reviews")
    op.drop_index(op.f("ix_reviews_candidate_id"), table_name="reviews")
    op.drop_table("reviews")

    op.drop_index(op.f("ix_candidates_needs_investigation"), table_name="candidates")
    op.drop_index(op.f("ix_candidates_locked_by_user_id"), table_name="candidates")
    op.drop_constraint("fk_candidates_locked_by_user", "candidates", type_="foreignkey")
    op.drop_column("candidates", "rejection_reason")
    op.drop_column("candidates", "decision_source")
    op.drop_column("candidates", "needs_investigation")
    op.drop_column("candidates", "locked_until")
    op.drop_column("candidates", "locked_by_user_id")
