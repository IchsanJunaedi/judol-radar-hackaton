"""Job queue di atas PostgreSQL (FOR UPDATE SKIP LOCKED) — aman untuk banyak worker."""

from datetime import datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Job, JobStatus, utcnow

MAX_ERROR_LEN = 2000
MAX_RETRY_DELAY_SECONDS = 3600


def enqueue(
    db: Session,
    kind: str,
    payload: dict | None = None,
    *,
    dedup_key: str | None = None,
    priority: int = 0,
    run_after: datetime | None = None,
    max_attempts: int | None = None,
) -> Job | None:
    """Return Job baru, atau None jika job aktif dengan dedup_key sama sudah ada."""
    job = Job(
        kind=kind,
        payload=payload or {},
        dedup_key=dedup_key,
        priority=priority,
        run_after=run_after or utcnow(),
        max_attempts=max_attempts or get_settings().job_max_attempts,
    )
    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
    except IntegrityError:
        return None
    return job


def claim_next(
    db: Session, worker_id: str, kinds: list[str] | None = None, lease_seconds: int | None = None
) -> Job | None:
    """Ambil satu job. Job running yang lease-nya habis (worker mati) diambil ulang."""
    now = utcnow()
    lease = timedelta(seconds=lease_seconds or get_settings().job_lease_seconds)
    while True:
        eligible = or_(
            and_(Job.status == JobStatus.QUEUED.value, Job.run_after <= now),
            and_(Job.status == JobStatus.RUNNING.value, Job.locked_until < now),
        )
        stmt = select(Job).where(eligible)
        if kinds:
            stmt = stmt.where(Job.kind.in_(kinds))
        stmt = stmt.order_by(Job.priority.desc(), Job.id).limit(1).with_for_update(skip_locked=True)
        job = db.scalar(stmt)
        if job is None:
            db.commit()
            return None
        if job.attempts >= job.max_attempts:  # lease habis berulang kali
            job.status = JobStatus.FAILED.value
            job.last_error = "max attempts exceeded (lease expired)"
            job.finished_at = now
            job.locked_by = job.locked_until = None
            db.commit()
            continue
        job.status = JobStatus.RUNNING.value
        job.attempts += 1
        job.locked_by = worker_id
        job.locked_until = now + lease
        db.commit()
        return job


def _owned(db: Session, job_id: int, worker_id: str) -> Job | None:
    job = db.get(Job, job_id, with_for_update=True)
    if job is None or job.status != JobStatus.RUNNING.value or job.locked_by != worker_id:
        db.rollback()
        return None
    return job


def complete(db: Session, job_id: int, worker_id: str) -> bool:
    job = _owned(db, job_id, worker_id)
    if job is None:
        return False
    job.status = JobStatus.DONE.value
    job.finished_at = utcnow()
    job.locked_by = job.locked_until = None
    db.commit()
    return True


def fail(
    db: Session, job_id: int, worker_id: str, error: str, retry_delay_seconds: int = 30
) -> bool:
    """Retry dengan exponential backoff sampai max_attempts, lalu FAILED."""
    job = _owned(db, job_id, worker_id)
    if job is None:
        return False
    job.last_error = error[:MAX_ERROR_LEN]
    job.locked_by = job.locked_until = None
    if job.attempts >= job.max_attempts:
        job.status = JobStatus.FAILED.value
        job.finished_at = utcnow()
    else:
        job.status = JobStatus.QUEUED.value
        cap = min(MAX_RETRY_DELAY_SECONDS, get_settings().job_max_retry_delay_seconds)
        # Panggilan dari WorkerPool sudah menerima delay dari RetryPolicy (sudah eksponensial).
        # Jangan mengkuadratkan lagi: 30s -> 60s -> 120s, bukan 30s -> 120s -> 480s.
        # delay <= 0 berarti "retry segera" dan dipertahankan apa adanya.
        delay = 0 if retry_delay_seconds <= 0 else min(cap, retry_delay_seconds)
        job.run_after = utcnow() + timedelta(seconds=delay)
    db.commit()
    return True


def requeue_failed(db: Session, *, kind: str | None = None, limit: int = 50) -> int:
    """Dead-letter replay: masukkan ulang job FAILED ke antrean untuk dicoba kembali."""
    capped = max(1, min(limit, 500))
    stmt = (
        select(Job)
        .where(Job.status == JobStatus.FAILED.value)
        .order_by(Job.id.asc())
        .limit(capped)
        .with_for_update(skip_locked=True)
    )
    if kind:
        stmt = stmt.where(Job.kind == kind)
    rows = list(db.scalars(stmt))
    now = utcnow()
    for job in rows:
        job.status = JobStatus.QUEUED.value
        job.attempts = 0
        job.run_after = now
        job.locked_by = None
        job.locked_until = None
        job.finished_at = None
    db.commit()
    return len(rows)


def stats(db: Session) -> dict[str, int]:
    from sqlalchemy import func

    rows = db.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    out = {s.value: 0 for s in JobStatus}
    out.update({status: n for status, n in rows})
    return out


def release_all_for_tests(db: Session) -> None:  # pragma: no cover - helper
    db.execute(update(Job).values(status=JobStatus.QUEUED.value))
    db.commit()
