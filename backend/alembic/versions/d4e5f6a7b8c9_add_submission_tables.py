"""add submission_batches and submission_items tables

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-01 14:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: str | Sequence[str] | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "submission_batches",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("export_format", sa.String(length=16), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("max_batch_size_used", sa.Integer(), nullable=False),
        sa.Column("batch_interval_seconds_used", sa.Integer(), nullable=False),
        sa.Column("config_unverified_notice", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("exported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_submission_batches_created_by_user_id"),
        "submission_batches",
        ["created_by_user_id"],
    )
    op.create_index(op.f("ix_submission_batches_status"), "submission_batches", ["status"])
    op.create_index(op.f("ix_submission_batches_created_at"), "submission_batches", ["created_at"])

    op.create_table(
        "submission_items",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("batch_id", sa.BigInteger(), nullable=False),
        sa.Column("candidate_id", sa.BigInteger(), nullable=False),
        sa.Column("host_snapshot", sa.String(length=253), nullable=False),
        sa.Column("url_snapshot", sa.Text(), nullable=False),
        sa.Column("item_status", sa.String(length=20), nullable=False),
        sa.Column("committee_ref", sa.String(length=255), nullable=True),
        sa.Column("committee_notes", sa.Text(), nullable=True),
        sa.Column("confirmed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["submission_batches.id"]),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidates.id"]),
        sa.ForeignKeyConstraint(["confirmed_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("candidate_id"),
    )
    op.create_index(op.f("ix_submission_items_batch_id"), "submission_items", ["batch_id"])
    op.create_index(op.f("ix_submission_items_candidate_id"), "submission_items", ["candidate_id"])
    op.create_index(op.f("ix_submission_items_item_status"), "submission_items", ["item_status"])
    op.create_index(op.f("ix_submission_items_created_at"), "submission_items", ["created_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_submission_items_created_at"), table_name="submission_items")
    op.drop_index(op.f("ix_submission_items_item_status"), table_name="submission_items")
    op.drop_index(op.f("ix_submission_items_candidate_id"), table_name="submission_items")
    op.drop_index(op.f("ix_submission_items_batch_id"), table_name="submission_items")
    op.drop_table("submission_items")

    op.drop_index(op.f("ix_submission_batches_created_at"), table_name="submission_batches")
    op.drop_index(op.f("ix_submission_batches_status"), table_name="submission_batches")
    op.drop_index(
        op.f("ix_submission_batches_created_by_user_id"), table_name="submission_batches"
    )
    op.drop_table("submission_batches")
