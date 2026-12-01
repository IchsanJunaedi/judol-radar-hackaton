"""add infra_edge table

Revision ID: a1b2c3d4e5f6
Revises: 086689420b2b
Create Date: 2026-12-01 13:55:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "086689420b2b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "infra_edge",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("src_type", sa.String(length=32), nullable=False),
        sa.Column("src_value", sa.String(length=255), nullable=False),
        sa.Column("dst_type", sa.String(length=32), nullable=False),
        sa.Column("dst_value", sa.String(length=255), nullable=False),
        sa.Column("edge_type", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("raw_ref", sa.Text(), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_infra_edge_src_value"), "infra_edge", ["src_value"], unique=False)
    op.create_index(op.f("ix_infra_edge_dst_value"), "infra_edge", ["dst_value"], unique=False)
    op.create_index(op.f("ix_infra_edge_edge_type"), "infra_edge", ["edge_type"], unique=False)
    op.create_index(
        "uq_infra_edge_tuple",
        "infra_edge",
        ["src_type", "src_value", "dst_type", "dst_value", "edge_type"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_infra_edge_tuple", table_name="infra_edge")
    op.drop_index(op.f("ix_infra_edge_edge_type"), table_name="infra_edge")
    op.drop_index(op.f("ix_infra_edge_dst_value"), table_name="infra_edge")
    op.drop_index(op.f("ix_infra_edge_src_value"), table_name="infra_edge")
    op.drop_table("infra_edge")
