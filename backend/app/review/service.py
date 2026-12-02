"""Human Verification service: locking, Approve/Reject(+alasan)/Investigate, history, metrics.

Aturan domain wajib:
- Approve -> REVIEWED (approved internal), TIDAK PERNAH otomatis ke ACCEPTED.
- Reject oleh reviewer wajib disertai alasan dan ditandai decision_source='reviewer'.
- Semua transisi status melewati core/status.py + audit_log.
- Acceptance rate TIDAK ditampilkan sebelum ada konfirmasi resmi panitia.
"""

import json
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import service as auth
from app.core.config import Settings, get_settings
from app.core.status import CandidateStatus, TransitionError, check_transition
from app.db.models import (
    AuditLog,
    Candidate,
    CrawlRun,
    Evidence,
    Observation,
    Review,
    Role,
    User,
    utcnow,
)
from app.infra.graph import INFRA_LEAD_DISCLAIMER, InfraGraph


class ReviewDecision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    INVESTIGATE = "investigate"


class ReviewError(ValueError):
    pass


class ReviewLockError(ReviewError):
    pass


class ReviewConflictError(ReviewError):
    pass


class ReviewValidationError(ReviewError):
    pass


_INVESTIGATE_ALLOWED_STATUSES = {
    CandidateStatus.DISCOVERED,
    CandidateStatus.ANALYZED,
    CandidateStatus.EVIDENCE_READY,
}


def is_lock_active(candidate: Candidate, now: datetime | None = None) -> bool:
    ts = now or utcnow()
    return (
        candidate.locked_by_user_id is not None
        and candidate.locked_until is not None
        and candidate.locked_until > ts
    )


def acquire_lock(
    db: Session,
    candidate: Candidate,
    actor: User,
    *,
    lease_seconds: int | None = None,
    force_admin: bool = False,
    now: datetime | None = None,
    commit: bool = True,
) -> Candidate:
    """Kunci kandidat sementara agar dua reviewer tidak meninjau kandidat sama bersamaan."""
    ts = now or utcnow()
    if is_lock_active(candidate, ts) and candidate.locked_by_user_id != actor.id:
        if not (force_admin and actor.role == Role.ADMIN.value):
            raise ReviewLockError(
                f"candidate locked by user_id={candidate.locked_by_user_id} "
                f"until {candidate.locked_until.isoformat()}"
            )

    lease = lease_seconds or get_settings().review_lock_seconds
    candidate.locked_by_user_id = actor.id
    candidate.locked_until = ts + timedelta(seconds=lease)
    auth.audit(
        db,
        actor,
        "review.lock",
        "candidate",
        candidate.id,
        {"locked_until": candidate.locked_until.isoformat(), "force_admin": force_admin},
    )
    if commit:
        db.commit()
    return candidate


def release_lock(
    db: Session,
    candidate: Candidate,
    actor: User,
    *,
    now: datetime | None = None,
    commit: bool = True,
) -> Candidate:
    ts = now or utcnow()
    if (
        is_lock_active(candidate, ts)
        and candidate.locked_by_user_id != actor.id
        and actor.role != Role.ADMIN.value
    ):
        raise ReviewLockError("only the lock owner or admin can release an active lock")
    candidate.locked_by_user_id = None
    candidate.locked_until = None
    auth.audit(db, actor, "review.unlock", "candidate", candidate.id)
    if commit:
        db.commit()
    return candidate


def submit_review(
    db: Session,
    candidate: Candidate,
    actor: User,
    *,
    decision: ReviewDecision,
    reason: str | None = None,
    notes: str | None = None,
    expected_version: int | None = None,
    now: datetime | None = None,
    commit: bool = True,
) -> Review:
    """Jalankan keputusan reviewer: Approve -> REVIEWED, Reject (+alasan), atau Investigate."""
    ts = now or utcnow()

    if expected_version is not None and candidate.version != expected_version:
        raise ReviewConflictError(
            f"version conflict: expected {expected_version}, current {candidate.version}"
        )

    if is_lock_active(candidate, ts) and candidate.locked_by_user_id != actor.id:
        raise ReviewLockError(
            f"candidate locked by user_id={candidate.locked_by_user_id} "
            f"until {candidate.locked_until.isoformat()}"
        )

    cur = CandidateStatus(candidate.status)
    clean_reason = (reason or "").strip()[:2000] or None
    clean_notes = (notes or "").strip()[:2000] or None

    if decision == ReviewDecision.APPROVE:
        try:
            # Aturan domain #1: Approve hanya -> REVIEWED, TIDAK PERNAH ACCEPTED.
            check_transition(cur, CandidateStatus.REVIEWED)
        except TransitionError as e:
            raise ReviewValidationError(str(e)) from e
        target = CandidateStatus.REVIEWED
        candidate.status = target.value
        candidate.needs_investigation = False
        candidate.decision_source = "reviewer"
        candidate.rejection_reason = None
        candidate.locked_by_user_id = None
        candidate.locked_until = None

    elif decision == ReviewDecision.REJECT:
        if not clean_reason or len(clean_reason) < 3:
            raise ReviewValidationError("rejection reason is required (min 3 chars)")
        try:
            check_transition(cur, CandidateStatus.REJECTED)
        except TransitionError as e:
            raise ReviewValidationError(str(e)) from e
        target = CandidateStatus.REJECTED
        candidate.status = target.value
        candidate.needs_investigation = False
        candidate.decision_source = "reviewer"
        candidate.rejection_reason = clean_reason
        candidate.locked_by_user_id = None
        candidate.locked_until = None

    elif decision == ReviewDecision.INVESTIGATE:
        if cur not in _INVESTIGATE_ALLOWED_STATUSES:
            raise ReviewValidationError(f"cannot mark investigate from status {cur.value}")
        target = cur
        candidate.needs_investigation = True

    else:
        raise ReviewValidationError(f"unsupported review decision: {decision}")

    candidate.version += 1
    review_row = Review(
        candidate_id=candidate.id,
        reviewer_user_id=actor.id,
        decision=decision.value,
        decision_source="reviewer",
        from_status=cur.value,
        to_status=target.value,
        reason=clean_reason,
        notes=clean_notes,
    )
    db.add(review_row)
    db.flush()

    auth.audit(
        db,
        actor,
        f"review.{decision.value}",
        "candidate",
        candidate.id,
        {
            "review_id": review_row.id,
            "decision": decision.value,
            "decision_source": "reviewer",
            "from_status": cur.value,
            "to_status": target.value,
            "reason": clean_reason,
            "notes": clean_notes,
            "version": candidate.version,
        },
    )
    if commit:
        db.commit()
    return review_row


_REVIEWER_SETTABLE_STATUSES = {
    CandidateStatus.DISCOVERED,
    CandidateStatus.ANALYZED,
    CandidateStatus.EVIDENCE_READY,
    CandidateStatus.REVIEWED,
    CandidateStatus.REJECTED,
}


def change_candidate_status(
    db: Session,
    candidate: Candidate,
    actor: User,
    *,
    target_status: CandidateStatus,
    reason: str | None = None,
    expected_version: int | None = None,
    now: datetime | None = None,
    commit: bool = True,
) -> Candidate:
    """Izinkan reviewer/admin mengubah status kandidat antar-state non-panitia di /review."""
    ts = now or utcnow()

    if expected_version is not None and candidate.version != expected_version:
        raise ReviewConflictError(
            f"version conflict: expected {expected_version}, current {candidate.version}"
        )

    if is_lock_active(candidate, ts) and candidate.locked_by_user_id != actor.id:
        raise ReviewLockError(
            f"candidate locked by user_id={candidate.locked_by_user_id} "
            f"until {candidate.locked_until.isoformat()}"
        )

    if target_status not in _REVIEWER_SETTABLE_STATUSES:
        raise ReviewValidationError(
            f"status {target_status.value} tidak dapat diubah langsung oleh reviewer"
        )

    cur = CandidateStatus(candidate.status)
    if cur == CandidateStatus.ACCEPTED:
        raise ReviewValidationError("status ACCEPTED panitia tidak dapat diubah")

    clean_reason = (reason or "").strip()[:2000] or None
    if target_status == CandidateStatus.REJECTED and (not clean_reason or len(clean_reason) < 3):
        raise ReviewValidationError("rejection reason is required (min 3 chars)")

    candidate.status = target_status.value
    candidate.needs_investigation = False
    candidate.decision_source = "reviewer"
    candidate.rejection_reason = clean_reason if target_status == CandidateStatus.REJECTED else None
    candidate.locked_by_user_id = None
    candidate.locked_until = None
    candidate.version += 1

    decision_label = (
        ReviewDecision.REJECT.value
        if target_status == CandidateStatus.REJECTED
        else ReviewDecision.APPROVE.value
        if target_status == CandidateStatus.REVIEWED
        else f"status:{target_status.value.lower()}"
    )
    review_row = Review(
        candidate_id=candidate.id,
        reviewer_user_id=actor.id,
        decision=decision_label,
        decision_source="reviewer",
        from_status=cur.value,
        to_status=target_status.value,
        reason=clean_reason if target_status == CandidateStatus.REJECTED else None,
        notes=clean_reason if target_status != CandidateStatus.REJECTED else None,
    )
    db.add(review_row)
    db.flush()

    auth.audit(
        db,
        actor,
        "review.status_change",
        "candidate",
        candidate.id,
        {
            "review_id": review_row.id,
            "from_status": cur.value,
            "to_status": target_status.value,
            "reason": clean_reason,
            "version": candidate.version,
        },
    )
    if commit:
        db.commit()
    return candidate


def resolve_safe_artifact_path(
    file_path: str | None, *, settings: Settings | None = None
) -> Path | None:
    """Cegah path traversal: hanya izinkan file di dalam evidence_dir atau screenshot_dir."""
    if not file_path:
        return None
    st = settings or get_settings()
    allowed_roots = [Path(st.evidence_dir).resolve(), Path(st.screenshot_dir).resolve()]
    try:
        resolved = Path(file_path).resolve(strict=True)
    except OSError:
        return None
    if not resolved.is_file():
        return None
    for root in allowed_roots:
        try:
            resolved.relative_to(root)
            return resolved
        except ValueError:
            continue
    return None


def get_latest_screenshot_path(
    db: Session, candidate_id: int, *, settings: Settings | None = None
) -> Path | None:
    row = db.scalar(
        select(Evidence)
        .where(Evidence.candidate_id == candidate_id, Evidence.kind == "screenshot")
        .order_by(Evidence.id.desc())
        .limit(1)
    )
    if row is None:
        return None
    return resolve_safe_artifact_path(row.file_path, settings=settings)


def build_candidate_detail(
    db: Session, candidate: Candidate, *, settings: Settings | None = None
) -> dict[str, Any]:
    """Rakit tampilan detail kandidat lengkap untuk Evidence Viewer & Human Verification."""
    obs = list(
        db.scalars(
            select(Observation)
            .where(Observation.candidate_id == candidate.id)
            .order_by(Observation.observed_at.desc())
        )
    )
    runs = list(
        db.scalars(
            select(CrawlRun)
            .where(CrawlRun.candidate_id == candidate.id)
            .order_by(CrawlRun.created_at.desc())
            .limit(20)
        )
    )
    evs = list(
        db.scalars(
            select(Evidence)
            .where(Evidence.candidate_id == candidate.id)
            .order_by(Evidence.created_at.desc())
            .limit(50)
        )
    )
    rev_rows = db.execute(
        select(Review, User.name)
        .join(User, User.id == Review.reviewer_user_id)
        .where(Review.candidate_id == candidate.id)
        .order_by(Review.created_at.desc())
    ).all()

    # Coba muat snapshot bundle.json terbaru bila tersedia secara aman di disk
    latest_bundle: dict[str, Any] | None = None
    has_screenshot = False
    for ev in evs:
        if ev.kind == "screenshot" and resolve_safe_artifact_path(ev.file_path, settings=settings):
            has_screenshot = True
        if ev.kind == "snapshot_bundle" and latest_bundle is None:
            safe_path = resolve_safe_artifact_path(ev.file_path, settings=settings)
            if safe_path is not None:
                try:
                    latest_bundle = json.loads(safe_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    latest_bundle = None

    # Relasi infrastruktur dari graf in-memory (skip-list CDN/shared-hosting diterapkan).
    graph = InfraGraph.from_db(db)
    related = graph.related_domains(candidate.host)

    # Ringkasan terstruktur untuk reviewer: provider fingerprint, RDAP, redirect final, DNS/TLS.
    # UI tidak perlu mem-parsing JSON mentah bundle untuk data yang paling sering dipakai.
    review_summary = _build_review_summary(latest_bundle)

    return {
        "candidate": {
            "id": candidate.id,
            "host": candidate.host,
            "registrable_domain": candidate.registrable_domain,
            "first_url": candidate.first_url,
            "status": candidate.status,
            "risk_score": candidate.risk_score,
            "version": candidate.version,
            "needs_investigation": candidate.needs_investigation,
            "locked_by_user_id": candidate.locked_by_user_id,
            "locked_until": candidate.locked_until.isoformat() if candidate.locked_until else None,
            "lock_active": is_lock_active(candidate),
            "decision_source": candidate.decision_source,
            "rejection_reason": candidate.rejection_reason,
            "created_at": candidate.created_at.isoformat(),
            "updated_at": candidate.updated_at.isoformat(),
        },
        "observations": [
            {
                "id": o.id,
                "source": o.source,
                "method": o.method,
                "observed_at": o.observed_at.isoformat(),
                "raw_ref": o.raw_ref,
                "fetch_status": o.fetch_status,
                "was_duplicate": o.was_duplicate,
            }
            for o in obs
        ],
        "crawl_runs": [
            {
                "id": r.id,
                "url": r.url,
                "final_url": r.final_url,
                "status_code": r.status_code,
                "fetch_status": r.fetch_status,
                "engine": r.engine,
                "resolved_ip": r.resolved_ip,
                "elapsed_ms": r.elapsed_ms,
                "error": r.error,
                "created_at": r.created_at.isoformat(),
            }
            for r in runs
        ],
        "evidence": [
            {
                "id": e.id,
                "crawl_run_id": e.crawl_run_id,
                "kind": e.kind,
                "content_sha256": e.content_sha256,
                "payload_json": e.payload_json,
                "created_at": e.created_at.isoformat(),
            }
            for e in evs
        ],
        "latest_bundle": latest_bundle,
        "review_summary": review_summary,
        "screenshot_url": f"/api/candidates/{candidate.id}/screenshot" if has_screenshot else None,
        "infra_relations": [
            {
                "domain": rel.domain,
                "shared_nodes": [list(n) for n in rel.shared_nodes],
                "note": rel.note,
            }
            for rel in related
        ],
        "infra_disclaimer": INFRA_LEAD_DISCLAIMER,
        "reviews": [
            {
                "id": rev.id,
                "reviewer_user_id": rev.reviewer_user_id,
                "reviewer_name": uname,
                "decision": rev.decision,
                "decision_source": rev.decision_source,
                "from_status": rev.from_status,
                "to_status": rev.to_status,
                "reason": rev.reason,
                "notes": rev.notes,
                "created_at": rev.created_at.isoformat(),
            }
            for rev, uname in rev_rows
        ],
    }


def _build_review_summary(bundle: dict[str, Any] | None) -> dict[str, Any]:
    """Rangkum data bukti yang paling dibutuhkan reviewer, dari bundle evidence terbaru.

    Field yang tidak tersedia dikembalikan sebagai None/[] agar UI dapat menampilkan
    "belum ada data" secara eksplisit, bukan menyembunyikan bagian.
    """
    if not isinstance(bundle, dict):
        return {
            "providers": [],
            "provider_highest_confidence": None,
            "rdap": None,
            "redirect": None,
            "dns": None,
            "tls": None,
            "ad_network_domains": [],
            "ad_landing_leads": [],
            "likely_false_positive": None,
            "possible_hijack_victim": None,
            "suspected_operator": None,
            "priority": None,
        }

    providers_raw = bundle.get("provider_fingerprints") or {}
    providers = [
        {
            "name": m.get("provider_name"),
            "slug": m.get("provider_slug"),
            "confidence": m.get("confidence"),
            "technical_hits": list(m.get("technical_hits") or [])[:5],
            "content_hits": list(m.get("content_hits") or [])[:5],
        }
        for m in (providers_raw.get("matches") or [])
        if isinstance(m, dict)
    ]

    rdap_raw = bundle.get("rdap") or None
    rdap = (
        {
            "registrar": rdap_raw.get("registrar"),
            "registered_at": rdap_raw.get("registered_at"),
            "expires_at": rdap_raw.get("expires_at"),
            "statuses": list(rdap_raw.get("statuses") or [])[:6],
            "nameservers": list(rdap_raw.get("nameservers") or [])[:6],
            "fetch_status": rdap_raw.get("fetch_status"),
        }
        if isinstance(rdap_raw, dict)
        else None
    )

    redir_raw = bundle.get("redirect_chain") or None
    redirect = (
        {
            "initial_url": redir_raw.get("initial_url"),
            "final_url": redir_raw.get("final_url"),
            "hop_count": redir_raw.get("hop_count"),
            "crossed_registrable_domain": redir_raw.get("crossed_registrable_domain"),
            "domains_visited": list(redir_raw.get("domains_visited") or [])[:8],
            "meta_refresh_url": redir_raw.get("meta_refresh_url"),
        }
        if isinstance(redir_raw, dict)
        else None
    )

    dns_raw = bundle.get("dns") or None
    dns = (
        {
            "a": list(dns_raw.get("a") or [])[:6],
            "aaaa": list(dns_raw.get("aaaa") or [])[:4],
            "ns": list(dns_raw.get("ns") or [])[:6],
            "cname": list(dns_raw.get("cname") or [])[:4],
        }
        if isinstance(dns_raw, dict)
        else None
    )

    tls_raw = bundle.get("tls") or None
    tls = (
        {
            "issuer_cn": tls_raw.get("issuer_cn"),
            "issuer_org": tls_raw.get("issuer_org"),
            "not_after": tls_raw.get("not_after"),
            "sha256_fingerprint": tls_raw.get("sha256_fingerprint"),
            "san_domains": list(tls_raw.get("san_domains") or [])[:8],
            "fetch_status": tls_raw.get("fetch_status"),
        }
        if isinstance(tls_raw, dict)
        else None
    )

    ad_raw = bundle.get("ad_analysis") or {}

    return {
        "providers": providers,
        "provider_highest_confidence": providers_raw.get("highest_confidence")
        if isinstance(providers_raw, dict)
        else None,
        "rdap": rdap,
        "redirect": redirect,
        "dns": dns,
        "tls": tls,
        "ad_network_domains": list(ad_raw.get("ad_network_domains") or [])[:8]
        if isinstance(ad_raw, dict)
        else [],
        "ad_landing_leads": list(ad_raw.get("landing_leads") or [])[:8]
        if isinstance(ad_raw, dict)
        else [],        "likely_false_positive": bundle.get("likely_false_positive"),
        "possible_hijack_victim": bundle.get("possible_hijack_victim"),
        "suspected_operator": bundle.get("suspected_operator"),
        "priority": bundle.get("priority"),
    }


def compute_metrics(db: Session) -> dict[str, Any]:
    """Hitung metrik Project Brief §12. Acceptance rate disembunyikan sebelum ada hasil panitia."""
    status_rows = db.execute(
        select(Candidate.status, func.count()).group_by(Candidate.status)
    ).all()
    by_status = {s.value: 0 for s in CandidateStatus}
    for s, n in status_rows:
        by_status[s] = n

    unique_candidates = sum(by_status.values())
    total_obs = db.scalar(select(func.count()).select_from(Observation)) or 0
    dup_obs = (
        db.scalar(
            select(func.count()).select_from(Observation).where(Observation.was_duplicate.is_(True))
        )
        or 0
    )
    needs_inv = (
        db.scalar(
            select(func.count())
            .select_from(Candidate)
            .where(Candidate.needs_investigation.is_(True))
        )
        or 0
    )
    rej_reviewer = (
        db.scalar(
            select(func.count())
            .select_from(Candidate)
            .where(
                Candidate.status == CandidateStatus.REJECTED.value,
                Candidate.decision_source == "reviewer",
            )
        )
        or 0
    )
    rej_committee = (
        db.scalar(
            select(func.count())
            .select_from(Candidate)
            .where(
                Candidate.status == CandidateStatus.REJECTED.value,
                Candidate.decision_source == "committee",
            )
        )
        or 0
    )

    # Source yield per sumber discovery
    src_rows = db.execute(
        select(Observation.source, Observation.was_duplicate, func.count()).group_by(
            Observation.source, Observation.was_duplicate
        )
    ).all()
    source_yield: dict[str, dict[str, int]] = {}
    for src, is_dup, cnt in src_rows:
        entry = source_yield.setdefault(src, {"total": 0, "unique_created": 0, "duplicates": 0})
        entry["total"] += cnt
        if is_dup:
            entry["duplicates"] += cnt
        else:
            entry["unique_created"] += cnt

    # False positive rate dari evidence klasifikasi terbaru
    cls_payloads = list(
        db.scalars(select(Evidence.payload_json).where(Evidence.kind == "classification"))
    )
    cls_total = len(cls_payloads)
    cls_fp = sum(
        1 for p in cls_payloads if isinstance(p, dict) and p.get("likely_false_positive") is True
    )

    accepted = by_status[CandidateStatus.ACCEPTED.value]
    official_decided = accepted + rej_committee
    # Project Brief §12: Acceptance rate TIDAK ditampilkan sebelum ada hasil resmi panitia
    acceptance_rate = round(accepted / official_decided, 4) if official_decided > 0 else None

    reviewed_total = by_status[CandidateStatus.REVIEWED.value] + rej_reviewer
    rejection_rate = round(rej_reviewer / reviewed_total, 4) if reviewed_total > 0 else None

    return {
        "total_discovered": total_obs,
        "unique_candidates": unique_candidates,
        "by_status": by_status,
        "analyzed": by_status[CandidateStatus.ANALYZED.value],
        "evidence_ready": by_status[CandidateStatus.EVIDENCE_READY.value],
        "awaiting_review": by_status[CandidateStatus.EVIDENCE_READY.value],
        "needs_investigation": needs_inv,
        "approved_internal": by_status[CandidateStatus.REVIEWED.value],
        "rejected": by_status[CandidateStatus.REJECTED.value],
        "rejected_reviewer": rej_reviewer,
        "rejected_committee": rej_committee,
        "submitted": by_status[CandidateStatus.SUBMITTED.value],
        "pending": by_status[CandidateStatus.PENDING.value],
        "accepted_committee": accepted,
        "internal_duplicate_rate": round(dup_obs / total_obs, 4) if total_obs > 0 else 0.0,
        "rejection_rate": rejection_rate,
        "false_positive_rate": round(cls_fp / cls_total, 4) if cls_total > 0 else None,
        "acceptance_rate": acceptance_rate,
        "official_results_available": official_decided > 0,
        "source_yield": source_yield,
    }


def list_audit_logs(
    db: Session,
    *,
    action: str | None = None,
    entity_type: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    capped = max(1, min(limit, 500))
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(capped)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    rows = list(db.scalars(stmt))
    return [
        {
            "id": a.id,
            "ts": a.ts.isoformat(),
            "actor_user_id": a.actor_user_id,
            "action": a.action,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "detail": a.detail,
        }
        for a in rows
    ]
