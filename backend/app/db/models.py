from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.status import CandidateStatus
from app.db.base import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Role(StrEnum):
    ADMIN = "admin"
    REVIEWER = "reviewer"
    SUBMITTER = "submitter"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    role: Mapped[str] = mapped_column(String(16))
    # Hanya hash SHA-256 token (token berentropi tinggi); token mentah tidak disimpan.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    token_prefix: Mapped[str] = mapped_column(String(12))
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Candidate(Base):
    __tablename__ = "candidates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    host: Mapped[str] = mapped_column(String(253), unique=True)  # kunci dedup
    registrable_domain: Mapped[str] = mapped_column(String(253), index=True)
    first_url: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), default=CandidateStatus.DISCOVERED.value, index=True
    )
    risk_score: Mapped[float | None] = mapped_column()
    version: Mapped[int] = mapped_column(Integer, default=1)  # optimistic concurrency
    locked_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    needs_investigation: Mapped[bool] = mapped_column(default=False, index=True)
    decision_source: Mapped[str | None] = mapped_column(String(32))  # reviewer | committee
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    observations: Mapped[list["Observation"]] = relationship(back_populates="candidate")


class Observation(Base):
    """Provenance: setiap kali sebuah sumber melaporkan kandidat."""

    __tablename__ = "observations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    source: Mapped[str] = mapped_column(String(64), index=True)
    method: Mapped[str] = mapped_column(String(64))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    raw_ref: Mapped[str | None] = mapped_column(Text)
    fetch_status: Mapped[str] = mapped_column(String(32), default="ok")
    original_input: Mapped[str] = mapped_column(Text)
    was_duplicate: Mapped[bool] = mapped_column(default=False)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    candidate: Mapped[Candidate] = relationship(back_populates="observations")


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.QUEUED.value)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    locked_by: Mapped[str | None] = mapped_column(String(64))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dedup_key: Mapped[str | None] = mapped_column(String(200))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_jobs_claim", "status", "run_after", "priority"),
        # Cegah job duplikat yang masih aktif untuk dedup_key yang sama.
        Index(
            "uq_jobs_active_dedup",
            "dedup_key",
            unique=True,
            postgresql_where=text("status IN ('queued','running') AND dedup_key IS NOT NULL"),
        ),
    )


class InfraEdge(Base):
    """Relasi infrastruktur (Domain -> IP/ASN/NS/Certificate) sebagai lead investigasi."""

    __tablename__ = "infra_edge"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    src_type: Mapped[str] = mapped_column(String(32))
    src_value: Mapped[str] = mapped_column(String(255), index=True)
    dst_type: Mapped[str] = mapped_column(String(32))
    dst_value: Mapped[str] = mapped_column(String(255), index=True)
    edge_type: Mapped[str] = mapped_column(String(32), index=True)
    source: Mapped[str] = mapped_column(String(64))
    raw_ref: Mapped[str | None] = mapped_column(Text)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (
        Index(
            "uq_infra_edge_tuple",
            "src_type",
            "src_value",
            "dst_type",
            "dst_value",
            "edge_type",
            unique=True,
        ),
    )


class CrawlRun(Base):
    """Riwayat satu eksekusi crawl/analisis untuk kandidat."""

    __tablename__ = "crawl_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    url: Mapped[str] = mapped_column(Text)
    final_url: Mapped[str | None] = mapped_column(Text)
    status_code: Mapped[int | None] = mapped_column(Integer)
    fetch_status: Mapped[str] = mapped_column(String(32), default="ok")
    engine: Mapped[str] = mapped_column(String(16), default="http")
    resolved_ip: Mapped[str | None] = mapped_column(String(64))
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class Evidence(Base):
    """Bukti teknis/artefak hasil analisis per kandidat untuk ditinjau reviewer."""

    __tablename__ = "evidence"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    crawl_run_id: Mapped[int | None] = mapped_column(ForeignKey("crawl_runs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    file_path: Mapped[str | None] = mapped_column(Text)
    content_sha256: Mapped[str | None] = mapped_column(String(64))
    payload_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class Review(Base):
    """Riwayat keputusan verifikasi manusia (Approve -> REVIEWED, Reject, Investigate)."""

    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), index=True)
    reviewer_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    decision: Mapped[str] = mapped_column(String(24), index=True)  # approve | reject | investigate
    decision_source: Mapped[str] = mapped_column(String(32), default="reviewer")
    from_status: Mapped[str] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class SubmissionBatch(Base):
    """Batch export manual untuk submission ke panitia (tanpa otomasi form)."""

    __tablename__ = "submission_batches"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(24), default="submitted", index=True)
    export_format: Mapped[str] = mapped_column(String(16), default="csv")
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    max_batch_size_used: Mapped[int] = mapped_column(Integer)
    batch_interval_seconds_used: Mapped[int] = mapped_column(Integer)
    config_unverified_notice: Mapped[str] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    exported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class SubmissionItem(Base):
    """Satu kandidat dalam batch submission — unik per candidate_id (anti duplikat submit)."""

    __tablename__ = "submission_items"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("submission_batches.id"), index=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"), unique=True, index=True)
    host_snapshot: Mapped[str] = mapped_column(String(253))
    url_snapshot: Mapped[str] = mapped_column(Text)
    item_status: Mapped[str] = mapped_column(String(20), default="SUBMITTED", index=True)
    committee_ref: Mapped[str | None] = mapped_column(String(255))
    committee_notes: Mapped[str | None] = mapped_column(Text)
    confirmed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class LinkBoardUsedMark(Base):
    """Tanda bersama: link kandidat sudah dipakai (sinkron antar operator di link board)."""

    __tablename__ = "link_board_used_marks"

    candidate_id: Mapped[int] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), primary_key=True
    )
    marked_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    marked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
