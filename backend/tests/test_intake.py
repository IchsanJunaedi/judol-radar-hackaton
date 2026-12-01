import threading

import pytest
from sqlalchemy import func, select

from app.core.normalize import InvalidTarget
from app.db.models import Candidate, Job, Observation
from app.intake import service as intake


def test_ingest_creates_candidate_with_provenance_and_job(db):
    r = intake.ingest(
        db, "https://www.Slot88.xyz/login", source="manual", method="api", raw_ref="ref1"
    )
    assert r.created and r.candidate.host == "slot88.xyz" and r.candidate.status == "DISCOVERED"
    obs = db.scalar(select(Observation))
    assert (obs.source, obs.method, obs.raw_ref, obs.fetch_status) == (
        "manual",
        "api",
        "ref1",
        "ok",
    )
    assert obs.observed_at is not None and obs.was_duplicate is False
    job = db.scalar(select(Job))
    assert job.kind == intake.ANALYZE_JOB and job.payload == {"candidate_id": r.candidate.id}


def test_internal_dedup_across_variants_and_sources(db):
    a = intake.ingest(db, "example.com", source="s1", method="m")
    b = intake.ingest(db, "http://WWW.example.com/other", source="s2", method="m")
    c = intake.ingest(db, "hxxp://example[.]com", source="s3", method="m")
    assert a.created and not b.created and not c.created
    assert a.candidate.id == b.candidate.id == c.candidate.id
    assert db.scalar(select(func.count()).select_from(Candidate)) == 1
    assert db.scalar(select(func.count()).select_from(Observation)) == 3  # provenance dijaga
    assert db.scalar(select(func.count()).select_from(Job)) == 1  # tidak ada job ganda


def test_subdomains_are_distinct_candidates(db):
    intake.ingest(db, "a.example.com", source="s", method="m")
    r = intake.ingest(db, "b.example.com", source="s", method="m")
    assert r.created
    assert r.candidate.registrable_domain == "example.com"


def test_invalid_raises_and_stores_nothing(db):
    with pytest.raises(InvalidTarget):
        intake.ingest(db, "http://127.0.0.1", source="s", method="m")
    assert db.scalar(select(func.count()).select_from(Candidate)) == 0


def test_ingest_many_summary(db):
    s = intake.ingest_many(
        db, ["a.com", "b.com", "www.a.com", "localhost", "", "c.com"], source="csv", method="csv"
    )
    assert (s.total, s.created, s.duplicates, s.invalid) == (6, 3, 1, 2)
    assert db.scalar(select(func.count()).select_from(Candidate)) == 3


def test_concurrent_ingest_same_domain_yields_one_candidate(factory, db):
    results = []

    def worker():
        with factory() as s:
            results.append(intake.ingest(s, "race.example.com", source="s", method="m").created)

    ts = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert results.count(True) == 1 and len(results) == 8
    assert db.scalar(select(func.count()).select_from(Candidate)) == 1


def test_parse_csv_header_and_plain():
    assert intake.parse_csv_targets(b"id,Domain\n1,a.com\n2,b.com\n") == ["a.com", "b.com"]
    assert intake.parse_csv_targets(b"a.com\nb.com\n") == ["a.com", "b.com"]
    assert intake.parse_csv_targets(b"url\nhttp://x.com/a\n") == ["http://x.com/a"]
    assert intake.parse_csv_targets(b"") == []


def test_parse_csv_limits(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "csv_max_rows", 2)
    with pytest.raises(intake.CsvError):
        intake.parse_csv_targets(b"a.com\nb.com\nc.com\n")
    with pytest.raises(intake.CsvError):
        intake.parse_csv_targets(b"\xff\xfe\x00bad")


def test_api_intake_and_csv(client, tokens):
    r = tokens["reviewer"]
    j = client.post("/api/candidates", json={"url": "Foo.com"}, headers=r).json()
    assert j["created"] is True and j["candidate"]["host"] == "foo.com"
    assert (
        client.post("/api/candidates", json={"url": "www.foo.com"}, headers=r).json()["created"]
        is False
    )
    assert client.post("/api/candidates", json={"url": "10.0.0.1"}, headers=r).status_code == 422
    csv_data = b"domain\nbar.com\nfoo.com\nnot a domain\n"
    res = client.post("/api/candidates/import-csv", files={"file": ("x.csv", csv_data)}, headers=r)
    assert res.status_code == 200
    body = res.json()
    assert (body["created"], body["duplicates"], body["invalid"]) == (1, 1, 1)
    assert len(client.get("/api/candidates", headers=r).json()) == 2
    assert client.get("/api/stats", headers=r).json()["candidates_by_status"] == {"DISCOVERED": 2}
