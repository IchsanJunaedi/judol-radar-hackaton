"""Domain intake: normalisasi → dedup atomik → provenance → job analisis."""

import csv
import io
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.normalize import InvalidTarget, normalize
from app.db.models import Candidate, Observation, User, utcnow
from app.queue import jobs

ANALYZE_JOB = "analyze_candidate"


@dataclass
class IngestResult:
    candidate: Candidate
    created: bool  # True = kandidat baru; False = duplikat internal


def ingest(
    db: Session,
    raw: str,
    *,
    source: str,
    method: str,
    raw_ref: str | None = None,
    fetch_status: str = "ok",
    observed_at: datetime | None = None,
    actor: User | None = None,
    job_depth: int = 0,
    commit: bool = True,
) -> IngestResult:
    """Raise InvalidTarget jika input bukan kandidat domain yang valid."""
    n = normalize(raw)
    # Dedup atomik di level DB: aman untuk ingest paralel dari dua operator/worker.
    ins = (
        pg_insert(Candidate)
        .values(host=n.host, registrable_domain=n.registrable_domain, first_url=n.url)
        .on_conflict_do_nothing(index_elements=["host"])
        .returning(Candidate.id)
    )
    new_id = db.scalar(ins)
    created = new_id is not None
    cand = (
        db.get(Candidate, new_id)
        if created
        else db.scalar(select(Candidate).where(Candidate.host == n.host))
    )
    assert cand is not None
    db.add(
        Observation(
            candidate_id=cand.id,
            source=source,
            method=method,
            observed_at=observed_at or utcnow(),
            raw_ref=raw_ref,
            fetch_status=fetch_status,
            original_input=raw[:2048],
            was_duplicate=not created,
            created_by_user_id=actor.id if actor else None,
        )
    )
    if created:
        payload: dict[str, int] = {"candidate_id": cand.id}
        if job_depth > 0:
            payload["depth"] = job_depth
        jobs.enqueue(db, ANALYZE_JOB, payload, dedup_key=f"analyze:{cand.id}")
    if commit:
        db.commit()
    return IngestResult(cand, created)


@dataclass
class BatchSummary:
    total: int = 0
    created: int = 0
    duplicates: int = 0
    invalid: int = 0
    # Target yang sengaja tidak dijadikan kandidat karena jelas bukan operator (vendor,
    # media, regulator, platform). Bukan error: disaring sebelum intake.
    filtered_noise: int = 0
    invalid_samples: list[dict] = field(default_factory=list)
    noise_samples: list[dict] = field(default_factory=list)


def ingest_many(
    db: Session,
    items: list[str],
    *,
    source: str,
    method: str,
    raw_ref: str | None = None,
    actor: User | None = None,
) -> BatchSummary:
    s = BatchSummary()
    for raw in items:
        s.total += 1
        try:
            with db.begin_nested():
                r = ingest(
                    db,
                    raw,
                    source=source,
                    method=method,
                    raw_ref=raw_ref,
                    actor=actor,
                    commit=False,
                )
        except InvalidTarget as e:
            s.invalid += 1
            if len(s.invalid_samples) < 20:
                s.invalid_samples.append({"input": raw[:200], "reason": str(e)})
            continue
        if r.created:
            s.created += 1
        else:
            s.duplicates += 1
    db.commit()
    return s


class CsvError(ValueError):
    pass


def parse_csv_targets(data: bytes) -> list[str]:
    """Ambil kolom 'url'/'domain'/'host' (case-insensitive) bila ada header, else kolom pertama."""
    st = get_settings()
    if len(data) > st.csv_max_bytes:
        raise CsvError("file too large")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise CsvError("file must be UTF-8") from e
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if r and any(c.strip() for c in r)]
    if not rows:
        return []
    header = [c.strip().lower() for c in rows[0]]
    col = next((header.index(k) for k in ("url", "domain", "host") if k in header), None)
    body = rows[1:] if col is not None else rows
    col = col or 0
    out = [r[col].strip() for r in body if len(r) > col and r[col].strip()]
    if len(out) > st.csv_max_rows:
        raise CsvError(f"too many rows (max {st.csv_max_rows})")
    return out
