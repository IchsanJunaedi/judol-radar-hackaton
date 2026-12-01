"""add crawl_runs and evidence tables

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-01 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2c3d4e5f6a7"
down_revision: str | Sequence[str] | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "crawl_runs",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("candidate_id", sa.BigInteger(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("final_url", sa.Text(), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("fetch_status", sa.String(length=32), nullable=False),
        sa.Column("engine", sa.String(length=16), nullable=False),
        sa.Column("resolved_ip", sa.String(length=64), nullable=True),
        sa.Column("elapsed_ms", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidates.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_crawl_runs_candidate_id"), "crawl_runs", ["candidate_id"])
    op.create_index(op.f("ix_crawl_runs_created_at"), "crawl_runs", ["created_at"])

    op.create_table(
        "evidence",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("candidate_id", sa.BigInteger(), nullable=False),
        sa.Column("crawl_run_id", sa.BigInteger(), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("content_sha256", sa.String(length=64), nullable=True),
        sa.Column("payload_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidates.id"]),
        sa.ForeignKeyConstraint(["crawl_run_id"], ["crawl_runs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_evidence_candidate_id"), "evidence", ["candidate_id"])
    op.create_index(op.f("ix_evidence_crawl_run_id"), "evidence", ["crawl_run_id"])
    op.create_index(op.f("ix_evidence_kind"), "evidence", ["kind"])
    op.create_index(op.f("ix_evidence_created_at"), "evidence", ["created_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_evidence_created_at"), table_name="evidence")
    op.drop_index(op.f("ix_evidence_kind"), table_name="evidence")
    op.drop_index(op.f("ix_evidence_crawl_run_id"), table_name="evidence")
    op.drop_index(op.f("ix_evidence_candidate_id"), table_name="evidence")
    op.drop_table("evidence")
    op.drop_index(op.f("ix_crawl_runs_created_at"), table_name="crawl_runs")
    op.drop_index(op.f("ix_crawl_runs_candidate_id"), table_name="crawl_runs")
    op.drop_table("crawl_runs")
