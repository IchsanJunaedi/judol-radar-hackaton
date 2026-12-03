"""add link_board_used_marks table

Revision ID: e5f6a7b8c0d1
Revises: d4e5f6a7b8c9
Create Date: 2026-12-04 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5f6a7b8c0d1"
down_revision: str | Sequence[str] | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "link_board_used_marks",
        sa.Column("candidate_id", sa.BigInteger(), nullable=False),
        sa.Column("marked_by_user_id", sa.Integer(), nullable=False),
        sa.Column("marked_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidates.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["marked_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("candidate_id"),
    )
    op.create_index(
        op.f("ix_link_board_used_marks_marked_by_user_id"),
        "link_board_used_marks",
        ["marked_by_user_id"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_link_board_used_marks_marked_by_user_id"), table_name="link_board_used_marks")
    op.drop_table("link_board_used_marks")
