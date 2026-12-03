"""Kartu link siap salin: kelompok status, 20 URL per kartu (dari konfigurasi)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.status import SUBMITTER_VISIBLE, CandidateStatus
from app.db.models import Candidate, LinkBoardUsedMark, User


class LinkBoardGroup(StrEnum):
    APPROVED = "approved"
    ANALYZED = "analyzed"
    DISCOVERED = "discovered"
    INVESTIGATION = "investigation"
    REJECTED = "rejected"


GROUP_ORDER: tuple[LinkBoardGroup, ...] = (
    LinkBoardGroup.APPROVED,
    LinkBoardGroup.ANALYZED,
    LinkBoardGroup.DISCOVERED,
    LinkBoardGroup.INVESTIGATION,
    LinkBoardGroup.REJECTED,
)

_GROUP_LABELS: dict[LinkBoardGroup, str] = {
    LinkBoardGroup.APPROVED: "Approved (internal)",
    LinkBoardGroup.ANALYZED: "Analyzed",
    LinkBoardGroup.DISCOVERED: "Discovered",
    LinkBoardGroup.INVESTIGATION: "Investigation",
    LinkBoardGroup.REJECTED: "Rejected",
}

_APPROVED_STATUSES = {
    CandidateStatus.REVIEWED,
    CandidateStatus.SUBMITTED,
    CandidateStatus.PENDING,
    CandidateStatus.ACCEPTED,
}
_ANALYZED_STATUSES = {CandidateStatus.ANALYZED, CandidateStatus.EVIDENCE_READY}

CONFIG_UNVERIFIED_NOTICE = (
    "Batas batch/jeda mengikuti konfigurasi aplikasi; "
    "belum diverifikasi ke ketentuan resmi panitia.",
)


class LinkBoardUsageError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class LinkRow:
    candidate_id: int
    url: str
    host: str
    status: str
    risk_score: float | None
    needs_investigation: bool


def _classify(candidate: Candidate) -> LinkBoardGroup:
    status = CandidateStatus(candidate.status)
    if status == CandidateStatus.REJECTED:
        return LinkBoardGroup.REJECTED
    if candidate.needs_investigation:
        return LinkBoardGroup.INVESTIGATION
    if status in _APPROVED_STATUSES:
        return LinkBoardGroup.APPROVED
    if status in _ANALYZED_STATUSES:
        return LinkBoardGroup.ANALYZED
    return LinkBoardGroup.DISCOVERED


def _serialize_link(c: Candidate) -> LinkRow:
    return LinkRow(
        candidate_id=c.id,
        url=c.first_url,
        host=c.host,
        status=c.status,
        risk_score=c.risk_score,
        needs_investigation=c.needs_investigation,
    )


def _chunk(rows: list[LinkRow], size: int) -> list[list[LinkRow]]:
    if not rows:
        return []
    size = max(1, size)
    return [rows[i : i + size] for i in range(0, len(rows), size)]


def parse_group_filter(raw: str | None) -> set[LinkBoardGroup] | None:
    if not raw or not raw.strip():
        return None
    out: set[LinkBoardGroup] = set()
    for part in raw.split(","):
        key = part.strip().lower()
        if not key:
            continue
        try:
            out.add(LinkBoardGroup(key))
        except ValueError:
            continue
    return out or None


def list_used_candidate_ids(db: Session) -> set[int]:
    return set(db.scalars(select(LinkBoardUsedMark.candidate_id)))


def set_link_board_used(
    db: Session,
    candidate: Candidate,
    actor: User,
    *,
    used: bool,
    submitter_view: bool,
) -> None:
    if submitter_view and candidate.status not in {s.value for s in SUBMITTER_VISIBLE}:
        raise LinkBoardUsageError("candidate not visible for this role")
    if used:
        existing = db.get(LinkBoardUsedMark, candidate.id)
        if existing is None:
            db.add(
                LinkBoardUsedMark(
                    candidate_id=candidate.id,
                    marked_by_user_id=actor.id,
                )
            )
        else:
            from datetime import UTC, datetime

            existing.marked_by_user_id = actor.id
            existing.marked_at = datetime.now(UTC)
    else:
        db.execute(delete(LinkBoardUsedMark).where(LinkBoardUsedMark.candidate_id == candidate.id))


def clear_link_board_used(db: Session) -> int:
    res = db.execute(delete(LinkBoardUsedMark))
    return int(res.rowcount or 0)


def bulk_set_link_board_used(
    db: Session,
    candidate_ids: list[int],
    actor: User,
    *,
    used: bool,
    submitter_view: bool,
) -> int:
    unique: list[int] = []
    seen: set[int] = set()
    for cid in candidate_ids:
        if cid not in seen:
            seen.add(cid)
            unique.append(cid)
    if not unique:
        return 0
    max_batch = max(1, get_settings().submission_max_batch_size)
    if len(unique) > max_batch:
        raise LinkBoardUsageError(
            f"bulk usage supports at most {max_batch} candidates per request"
        )
    for cid in unique:
        cand = db.get(Candidate, cid)
        if cand is None:
            raise LinkBoardUsageError(f"candidate {cid} not found")
        set_link_board_used(db, cand, actor, used=used, submitter_view=submitter_view)
    return len(unique)


def build_link_board(
    db: Session,
    *,
    groups: set[LinkBoardGroup] | None = None,
    submitter_view: bool = False,
) -> dict[str, Any]:
    st = get_settings()
    card_size = max(1, st.submission_max_batch_size)
    used_ids = list_used_candidate_ids(db)

    stmt = select(Candidate).order_by(
        Candidate.risk_score.desc().nullslast(), Candidate.id.desc()
    )
    if submitter_view:
        stmt = stmt.where(Candidate.status.in_([s.value for s in SUBMITTER_VISIBLE]))

    buckets: dict[LinkBoardGroup, list[LinkRow]] = {g: [] for g in GROUP_ORDER}
    for cand in db.scalars(stmt):
        buckets[_classify(cand)].append(_serialize_link(cand))

    active_groups = [g for g in GROUP_ORDER if not groups or g in groups]

    out_groups: list[dict[str, Any]] = []
    for key in active_groups:
        links = buckets[key]
        cards: list[dict[str, Any]] = []
        for idx, chunk in enumerate(_chunk(links, card_size), start=1):
            urls = [r.url for r in chunk]
            cards.append(
                {
                    "card_index": idx,
                    "link_count": len(chunk),
                    "links": [
                        {
                            "candidate_id": r.candidate_id,
                            "url": r.url,
                            "host": r.host,
                            "status": r.status,
                            "risk_score": r.risk_score,
                            "needs_investigation": r.needs_investigation,
                            "used": r.candidate_id in used_ids,
                        }
                        for r in chunk
                    ],
                    "copy_text": "\n".join(urls),
                }
            )
        out_groups.append(
            {
                "key": key.value,
                "label": _GROUP_LABELS[key],
                "total_links": len(links),
                "card_count": len(cards),
                "cards": cards,
            }
        )

    return {
        "config": {
            "card_size": card_size,
            "batch_interval_seconds": st.submission_batch_interval_seconds,
            "config_unverified_notice": CONFIG_UNVERIFIED_NOTICE,
        },
        "used_candidate_ids": sorted(used_ids),
        "groups": out_groups,
    }
