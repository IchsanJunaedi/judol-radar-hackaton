"""Submission Manager: queue, batch (config), dedup, export CSV/TXT manual, & konfirmasi panitia.

Aturan domain wajib:
- Batas batch (default 20) & jeda (default 3 dtk) lewat konfigurasi, ditandai belum diverifikasi.
- Tidak ada otomasi pengiriman form kompetisi (MVP = export + submit manual).
- ACCEPTED hanya lewat aksi eksplisit 'catat konfirmasi panitia' (submitter/admin, wajib bukti).
- REJECTED dari panitia ditandai decision_source='committee' (terpisah dari reviewer).
"""

import csv
import io
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import service as auth
from app.core.config import Settings, get_settings
from app.core.status import CandidateStatus, TransitionError, check_transition
from app.db.models import Candidate, Role, SubmissionBatch, SubmissionItem, User, utcnow

CONFIG_UNVERIFIED_NOTICE = (
    "Batas batch dan jeda berasal dari konfigurasi (belum diverifikasi ke ketentuan resmi panitia)."
)
_SUBMITTER_ALLOWED_ROLES = {Role.SUBMITTER.value, Role.ADMIN.value}


class ExportFormat(StrEnum):
    CSV = "csv"
    TXT = "txt"


class CommitteeOutcome(StrEnum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"


class SubmissionError(ValueError):
    pass


class SubmissionPermissionError(SubmissionError):
    pass


class SubmissionValidationError(SubmissionError):
    pass


class SubmissionDuplicateError(SubmissionError):
    pass


class SubmissionCooldownError(SubmissionError):
    def __init__(self, message: str, *, retry_after_seconds: float) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


def submission_config_info(settings: Settings | None = None) -> dict[str, Any]:
    st = settings or get_settings()
    return {
        "max_batch_size": st.submission_max_batch_size,
        "batch_interval_seconds": st.submission_batch_interval_seconds,
        "limits_verified": False,
        "notice": CONFIG_UNVERIFIED_NOTICE,
        "manual_export_only": True,
    }


def check_batch_cooldown(
    last_created_at: datetime | None,
    *,
    interval_seconds: int,
    now: datetime | None = None,
) -> None:
    if last_created_at is None or interval_seconds <= 0:
        return
    ts = now or utcnow()
    elapsed = (ts - last_created_at).total_seconds()
    if elapsed < interval_seconds:
        wait = round(max(0.1, interval_seconds - elapsed), 2)
        raise SubmissionCooldownError(
            f"batch interval cooldown active ({wait}s remaining; config={interval_seconds}s)",
            retry_after_seconds=wait,
        )


def list_submission_queue(db: Session, *, limit: int = 100) -> list[Candidate]:
    """Ambil kandidat REVIEWED yang belum pernah masuk submission_items (anti duplikat)."""
    capped = max(1, min(limit, 500))
    already_submitted = select(SubmissionItem.candidate_id)
    stmt = (
        select(Candidate)
        .where(
            Candidate.status == CandidateStatus.REVIEWED.value,
            Candidate.id.not_in(already_submitted),
        )
        .order_by(Candidate.risk_score.desc().nullslast(), Candidate.id.asc())
        .limit(capped)
    )
    return list(db.scalars(stmt))


def _ensure_submitter_role(actor: User) -> None:
    if actor.role not in _SUBMITTER_ALLOWED_ROLES:
        raise SubmissionPermissionError("only submitter or admin may perform submission actions")


def create_submission_batch(
    db: Session,
    actor: User,
    *,
    candidate_ids: list[int] | None = None,
    batch_size: int | None = None,
    export_format: ExportFormat = ExportFormat.CSV,
    notes: str | None = None,
    now: datetime | None = None,
    settings: Settings | None = None,
    # Parameter injeksi opsional untuk unit test murni tanpa PostgreSQL
    candidates_override: list[Candidate] | None = None,
    last_batch_created_at: datetime | None = None,
    skip_db_cooldown_lookup: bool = False,
    existing_submitted_ids: set[int] | None = None,
    commit: bool = True,
) -> tuple[SubmissionBatch, list[SubmissionItem]]:
    """Buat batch submission manual (<= config max_batch_size, patuh cooldown, dedup)."""
    _ensure_submitter_role(actor)
    st = settings or get_settings()
    ts = now or utcnow()

    max_batch = max(1, st.submission_max_batch_size)
    interval = max(0, st.submission_batch_interval_seconds)

    # 1. Validasi ukuran batch terhadap config
    if batch_size is not None and (batch_size < 1 or batch_size > max_batch):
        raise SubmissionValidationError(
            f"batch_size must be between 1 and configured max_batch_size={max_batch}"
        )

    deduped_req_ids: list[int] | None = None
    if candidate_ids is not None:
        deduped_req_ids = list(dict.fromkeys(candidate_ids))
        if not deduped_req_ids:
            raise SubmissionValidationError("candidate_ids must not be empty")
        if len(deduped_req_ids) > max_batch:
            raise SubmissionValidationError(
                f"requested {len(deduped_req_ids)} candidates exceeds max_batch_size={max_batch}"
            )

    # 2. Validasi jeda antar batch (cooldown config)
    last_ts = last_batch_created_at
    if not skip_db_cooldown_lookup and last_ts is None:
        last_ts = db.scalar(
            select(SubmissionBatch.created_at)
            .order_by(SubmissionBatch.created_at.desc())
            .limit(1)
        )
    check_batch_cooldown(last_ts, interval_seconds=interval, now=ts)

    # 3. Ambil kandidat & cek dedup internal
    if candidates_override is not None:
        selected = list(candidates_override)
        submitted_ids = existing_submitted_ids or set()
    else:
        submitted_ids = set(db.scalars(select(SubmissionItem.candidate_id)))
        if deduped_req_ids is not None:
            stmt = (
                select(Candidate)
                .where(Candidate.id.in_(deduped_req_ids))
                .with_for_update(skip_locked=True)
            )
            by_id = {c.id: c for c in db.scalars(stmt)}
            missing = [cid for cid in deduped_req_ids if cid not in by_id]
            if missing:
                raise SubmissionValidationError(f"candidates not found or locked: {missing}")
            selected = [by_id[cid] for cid in deduped_req_ids]
        else:
            take = min(batch_size or max_batch, max_batch)
            stmt = (
                select(Candidate)
                .where(
                    Candidate.status == CandidateStatus.REVIEWED.value,
                    Candidate.id.not_in(submitted_ids) if submitted_ids else True,
                )
                .order_by(Candidate.risk_score.desc().nullslast(), Candidate.id.asc())
                .limit(take)
                .with_for_update(skip_locked=True)
            )
            selected = list(db.scalars(stmt))

    if not selected:
        raise SubmissionValidationError("no eligible REVIEWED candidates in submission queue")

    # 4. Validasi setiap kandidat: harus REVIEWED & belum pernah disubmit
    seen_hosts: set[str] = set()
    final_candidates: list[Candidate] = []
    for cand in selected:
        if cand.id in submitted_ids:
            raise SubmissionDuplicateError(f"candidate {cand.id} ({cand.host}) already submitted")
        if cand.host in seen_hosts:
            continue
        cur = CandidateStatus(cand.status)
        try:
            check_transition(cur, CandidateStatus.SUBMITTED)
        except TransitionError as e:
            raise SubmissionValidationError(
                f"candidate {cand.id} ({cand.host}) cannot be submitted: {e}"
            ) from e
        seen_hosts.add(cand.host)
        final_candidates.append(cand)

    if len(final_candidates) > max_batch:
        raise SubmissionValidationError(
            f"selected {len(final_candidates)} candidates exceeds max_batch_size={max_batch}"
        )

    batch = SubmissionBatch(
        created_by_user_id=actor.id,
        status="submitted",
        export_format=export_format.value,
        item_count=len(final_candidates),
        max_batch_size_used=max_batch,
        batch_interval_seconds_used=interval,
        config_unverified_notice=CONFIG_UNVERIFIED_NOTICE,
        notes=(notes or "").strip()[:2000] or None,
        exported_at=ts,
        submitted_at=ts,
        created_at=ts,
    )
    db.add(batch)
    db.flush()

    items: list[SubmissionItem] = []
    for cand in final_candidates:
        cand.status = CandidateStatus.SUBMITTED.value
        cand.version += 1
        cand.locked_by_user_id = None
        cand.locked_until = None
        item = SubmissionItem(
            batch_id=batch.id,
            candidate_id=cand.id,
            host_snapshot=cand.host,
            url_snapshot=cand.first_url,
            item_status=CandidateStatus.SUBMITTED.value,
            created_at=ts,
        )
        db.add(item)
        items.append(item)
    db.flush()

    auth.audit(
        db,
        actor,
        "submission.batch_create",
        "submission_batch",
        batch.id,
        {
            "item_count": len(items),
            "candidate_ids": [c.id for c in final_candidates],
            "export_format": export_format.value,
            "max_batch_size_used": max_batch,
            "batch_interval_seconds_used": interval,
        },
    )
    if commit:
        db.commit()
    return batch, items


def render_batch_export(
    batch: SubmissionBatch,
    items: list[SubmissionItem],
    *,
    fmt: ExportFormat | None = None,
) -> tuple[str, str, str]:
    """Render export CSV atau TXT untuk submit manual oleh operator (tanpa otomasi form)."""
    eff_fmt = fmt or ExportFormat(batch.export_format)
    exported_iso = (batch.exported_at or utcnow()).isoformat()

    if eff_fmt == ExportFormat.TXT:
        lines = [item.host_snapshot for item in items]
        content = "\n".join(lines) + ("\n" if lines else "")
        return content, "text/plain; charset=utf-8", f"submission_batch_{batch.id}.txt"

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["batch_id", "candidate_id", "host", "url", "item_status", "exported_at"])
    for item in items:
        writer.writerow(
            [
                batch.id,
                item.candidate_id,
                item.host_snapshot,
                item.url_snapshot,
                item.item_status,
                exported_iso,
            ]
        )
    return buf.getvalue(), "text/csv; charset=utf-8", f"submission_batch_{batch.id}.csv"


def mark_batch_pending(
    db: Session,
    batch: SubmissionBatch,
    items: list[SubmissionItem],
    candidates_by_id: dict[int, Candidate],
    actor: User,
    *,
    committee_ref: str | None = None,
    notes: str | None = None,
    commit: bool = True,
) -> int:
    """Tandai item SUBMITTED pada batch menjadi PENDING menunggu konfirmasi panitia."""
    _ensure_submitter_role(actor)
    updated = 0
    clean_ref = (committee_ref or "").strip()[:255] or None
    clean_notes = (notes or "").strip()[:2000] or None

    for item in items:
        cand = candidates_by_id.get(item.candidate_id)
        if cand is None or cand.status != CandidateStatus.SUBMITTED.value:
            continue
        check_transition(CandidateStatus.SUBMITTED, CandidateStatus.PENDING)
        cand.status = CandidateStatus.PENDING.value
        cand.version += 1
        item.item_status = CandidateStatus.PENDING.value
        if clean_ref:
            item.committee_ref = clean_ref
        if clean_notes:
            item.committee_notes = clean_notes
        updated += 1

    if updated > 0:
        batch.status = "pending"
    auth.audit(
        db,
        actor,
        "submission.mark_pending",
        "submission_batch",
        batch.id,
        {"updated_items": updated, "committee_ref": clean_ref},
    )
    if commit:
        db.commit()
    return updated


def record_committee_confirmation(
    db: Session,
    candidate: Candidate,
    item: SubmissionItem,
    actor: User,
    *,
    outcome: CommitteeOutcome,
    evidence_note: str,
    committee_ref: str | None = None,
    now: datetime | None = None,
    commit: bool = True,
) -> SubmissionItem:
    """Catat konfirmasi resmi panitia (satu-satunya jalur sah ke ACCEPTED / committee REJECTED)."""
    _ensure_submitter_role(actor)
    clean_note = (evidence_note or "").strip()[:2000]
    if len(clean_note) < 3:
        raise SubmissionValidationError(
            "committee confirmation requires evidence/notes (min 3 chars)"
        )
    clean_ref = (committee_ref or "").strip()[:255] or None
    ts = now or utcnow()

    cur = CandidateStatus(candidate.status)
    target = CandidateStatus(outcome.value)
    try:
        check_transition(
            cur,
            target,
            committee_confirmation=(target == CandidateStatus.ACCEPTED),
        )
    except TransitionError as e:
        raise SubmissionValidationError(str(e)) from e

    candidate.status = target.value
    candidate.version += 1
    if target in (CandidateStatus.ACCEPTED, CandidateStatus.REJECTED):
        candidate.decision_source = "committee"
    if target == CandidateStatus.REJECTED:
        candidate.rejection_reason = clean_note

    item.item_status = target.value
    item.committee_notes = clean_note
    if clean_ref:
        item.committee_ref = clean_ref
    item.confirmed_by_user_id = actor.id
    item.confirmed_at = ts

    auth.audit(
        db,
        actor,
        f"committee.{target.value.lower()}",
        "candidate",
        candidate.id,
        {
            "submission_item_id": item.id,
            "batch_id": item.batch_id,
            "from_status": cur.value,
            "to_status": target.value,
            "decision_source": "committee",
            "committee_ref": clean_ref,
            "evidence_note": clean_note,
        },
    )
    if commit:
        db.commit()
    return item
