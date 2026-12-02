import threading
from datetime import timedelta

from sqlalchemy import select

from app.db.models import Job, JobStatus, utcnow
from app.queue import jobs


def test_enqueue_and_claim_complete(db):
    j = jobs.enqueue(db, "k", {"a": 1})
    db.commit()
    c = jobs.claim_next(db, "w1")
    assert c.id == j.id and c.status == "running" and c.attempts == 1
    assert jobs.claim_next(db, "w2") is None
    assert jobs.complete(db, c.id, "w1")
    assert db.get(Job, j.id).status == "done"


def test_priority_then_fifo(db):
    jobs.enqueue(db, "k", {"n": 1})
    jobs.enqueue(db, "k", {"n": 2}, priority=5)
    jobs.enqueue(db, "k", {"n": 3})
    db.commit()
    order = [jobs.claim_next(db, "w").payload["n"] for _ in range(3)]
    assert order == [2, 1, 3]


def test_dedup_key_blocks_active_but_not_finished(db):
    assert jobs.enqueue(db, "k", dedup_key="x") is not None
    db.commit()
    assert jobs.enqueue(db, "k", dedup_key="x") is None
    db.commit()
    c = jobs.claim_next(db, "w")
    assert jobs.enqueue(db, "k", dedup_key="x") is None  # running = aktif
    db.commit()
    jobs.complete(db, c.id, "w")
    assert jobs.enqueue(db, "k", dedup_key="x") is not None


def test_run_after_respected(db):
    jobs.enqueue(db, "k", run_after=utcnow() + timedelta(hours=1))
    db.commit()
    assert jobs.claim_next(db, "w") is None


def test_kind_filter(db):
    jobs.enqueue(db, "a")
    jobs.enqueue(db, "b")
    db.commit()
    assert jobs.claim_next(db, "w", kinds=["b"]).kind == "b"


def test_fail_retries_with_backoff_then_fails(db):
    j = jobs.enqueue(db, "k", max_attempts=2)
    db.commit()
    c = jobs.claim_next(db, "w")
    assert jobs.fail(db, c.id, "w", "boom", retry_delay_seconds=0)
    j = db.get(Job, j.id)
    db.refresh(j)
    assert j.status == "queued" and j.last_error == "boom"
    c = jobs.claim_next(db, "w")
    assert c.attempts == 2
    jobs.fail(db, c.id, "w", "boom2", retry_delay_seconds=0)
    db.refresh(j)
    assert j.status == "failed" and j.finished_at is not None


def test_only_owner_can_complete(db):
    jobs.enqueue(db, "k")
    db.commit()
    c = jobs.claim_next(db, "w1")
    assert jobs.complete(db, c.id, "intruder") is False
    assert jobs.complete(db, c.id, "w1") is True


def test_expired_lease_is_reclaimed(db):
    jobs.enqueue(db, "k")
    db.commit()
    c = jobs.claim_next(db, "dead", lease_seconds=1)
    j = db.get(Job, c.id)
    j.locked_until = utcnow() - timedelta(seconds=5)
    db.commit()
    again = jobs.claim_next(db, "alive")
    assert again.id == c.id and again.locked_by == "alive" and again.attempts == 2


def test_expired_lease_over_max_attempts_fails(db):
    jobs.enqueue(db, "k", max_attempts=1)
    db.commit()
    c = jobs.claim_next(db, "dead")
    row = db.get(Job, c.id)
    row.locked_until = utcnow() - timedelta(seconds=5)
    db.commit()
    assert jobs.claim_next(db, "alive") is None
    db.refresh(row)
    assert row.status == JobStatus.FAILED.value


def test_concurrent_claims_never_double_assign(factory, db):
    n = 40
    for i in range(n):
        jobs.enqueue(db, "k", {"i": i})
    db.commit()
    claimed: list[int] = []
    lock = threading.Lock()

    def worker(name):
        with factory() as s:
            while (j := jobs.claim_next(s, name)) is not None:
                with lock:
                    claimed.append(j.id)
                jobs.complete(s, j.id, name)

    ts = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(claimed) == n and len(set(claimed)) == n
    assert all(j.status == "done" for j in db.scalars(select(Job)))


def test_stats(db):
    jobs.enqueue(db, "k")
    db.commit()
    assert jobs.stats(db)["queued"] == 1


def test_fail_does_not_square_retry_delay(db):
    """Regresi P1 #13: RetryPolicy sudah eksponensial; jobs.fail tidak boleh mengkuadratkan."""
    from datetime import UTC, datetime

    j = jobs.enqueue(db, "k", max_attempts=5)
    db.commit()
    c = jobs.claim_next(db, "w")
    before = datetime.now(UTC)
    assert jobs.fail(db, c.id, "w", "boom", retry_delay_seconds=60)
    j = db.get(Job, j.id)
    db.refresh(j)
    scheduled = (j.run_after - before).total_seconds()
    # Harus ~60 detik pada attempt pertama, bukan ~120 (perilaku lama).
    assert 55 <= scheduled <= 75, scheduled
