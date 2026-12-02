"""Tests Phase 7: submission queue, config batch/cooldown, dedup, export, & konfirmasi panitia."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.auth.deps import current_user
from app.core.config import Settings
from app.core.status import CandidateStatus
from app.db.models import Candidate, Role, SubmissionBatch, SubmissionItem
from app.db.session import get_db
from app.main import create_app
from app.submission import (
    CONFIG_UNVERIFIED_NOTICE,
    CommitteeOutcome,
    ExportFormat,
    SubmissionCooldownError,
    SubmissionDuplicateError,
    SubmissionPermissionError,
    SubmissionValidationError,
    create_submission_batch,
    mark_batch_pending,
    record_committee_confirmation,
    render_batch_export,
    submission_config_info,
)


class _FakeDB:
    def __init__(self) -> None:
        self.added: list[object] = []
        self.commits = 0
        self.objects: dict[tuple[type, int], object] = {}

    def add(self, obj: object) -> None:
        self.added.append(obj)

    def flush(self) -> None:
        for idx, obj in enumerate(self.added, start=1):
            if getattr(obj, "id", None) is None:
                obj.id = idx
            self.objects[(type(obj), obj.id)] = obj

    def get(self, model, pk):
        return self.objects.get((model, pk))

    def scalars(self, stmt):
        return []

    def commit(self) -> None:
        self.commits += 1


def _cand(cid: int, host: str, status: str = CandidateStatus.REVIEWED.value):
    now = datetime(2026, 6, 2, 9, 0, 0, tzinfo=UTC)
    return SimpleNamespace(
        id=cid,
        host=host,
        registrable_domain=host,
        first_url=f"https://{host}/",
        status=status,
        risk_score=85.0,
        version=2,
        locked_by_user_id=None,
        locked_until=None,
        needs_investigation=False,
        decision_source="reviewer",
        rejection_reason=None,
        created_at=now,
        updated_at=now,
    )


def _user(uid: int, name: str, role: Role):
    return SimpleNamespace(id=uid, name=name, role=role.value, is_active=True)


def test_submission_config_marks_limits_unverified_and_manual_only():
    st = Settings(submission_max_batch_size=15, submission_batch_interval_seconds=5)
    info = submission_config_info(st)
    assert info["max_batch_size"] == 15
    assert info["batch_interval_seconds"] == 5
    assert info["limits_verified"] is False
    assert info["manual_export_only"] is True
    assert "belum diverifikasi" in info["notice"].lower()


def test_batch_creation_enforces_config_size_cooldown_dedup_and_rbac(monkeypatch):
    from app.auth import service as auth_service

    audits: list[str] = []
    monkeypatch.setattr(
        auth_service, "audit", lambda db, a, act, et, eid, d=None: audits.append(act)
    )

    t0 = datetime(2026, 6, 2, 10, 0, 0, tzinfo=UTC)
    st = Settings(submission_max_batch_size=2, submission_batch_interval_seconds=3)
    db = _FakeDB()
    sub = _user(10, "sub1", Role.SUBMITTER)
    rev = _user(11, "rev1", Role.REVIEWER)

    c1 = _cand(1, "slot1.example.xyz")
    c2 = _cand(2, "slot2.example.xyz")
    c3 = _cand(3, "slot3.example.xyz")

    # Reviewer tidak boleh membuat batch submission
    with pytest.raises(SubmissionPermissionError):
        create_submission_batch(
            db,
            rev,
            candidates_override=[c1],
            skip_db_cooldown_lookup=True,
            settings=st,
            now=t0,
        )

    # Melebihi max_batch_size=2 dari config ditolak
    with pytest.raises(SubmissionValidationError):
        create_submission_batch(
            db,
            sub,
            candidates_override=[c1, c2, c3],
            skip_db_cooldown_lookup=True,
            settings=st,
            now=t0,
        )

    # Cooldown jeda batch (2 detik < 3 detik config) ditolak
    with pytest.raises(SubmissionCooldownError) as exc_cd:
        create_submission_batch(
            db,
            sub,
            candidates_override=[c1],
            last_batch_created_at=t0 - timedelta(seconds=2),
            skip_db_cooldown_lookup=True,
            settings=st,
            now=t0,
        )
    assert exc_cd.value.retry_after_seconds >= 0.9

    # Kandidat belum REVIEWED ditolak
    c_raw = _cand(99, "raw.example.xyz", status=CandidateStatus.EVIDENCE_READY.value)
    with pytest.raises(SubmissionValidationError):
        create_submission_batch(
            db,
            sub,
            candidates_override=[c_raw],
            skip_db_cooldown_lookup=True,
            settings=st,
            now=t0,
        )

    # Kandidat duplikat sudah pernah disubmit ditolak
    with pytest.raises(SubmissionDuplicateError):
        create_submission_batch(
            db,
            sub,
            candidates_override=[c1],
            existing_submitted_ids={1},
            skip_db_cooldown_lookup=True,
            settings=st,
            now=t0,
        )

    # Batch valid (2 kandidat <= config 2, lewat cooldown) -> REVIEWED -> SUBMITTED
    batch, items = create_submission_batch(
        db,
        sub,
        candidates_override=[c1, c2],
        last_batch_created_at=t0 - timedelta(seconds=5),
        skip_db_cooldown_lookup=True,
        settings=st,
        now=t0,
    )
    assert batch.item_count == 2
    assert batch.max_batch_size_used == 2
    assert batch.batch_interval_seconds_used == 3
    assert batch.config_unverified_notice == CONFIG_UNVERIFIED_NOTICE
    assert c1.status == CandidateStatus.SUBMITTED.value
    assert c2.status == CandidateStatus.SUBMITTED.value
    assert len(items) == 2
    assert "submission.batch_create" in audits

    # Export CSV & TXT manual
    csv_text, csv_ct, csv_name = render_batch_export(batch, items, fmt=ExportFormat.CSV)
    assert "text/csv" in csv_ct and csv_name.endswith(".csv")
    assert "slot1.example.xyz" in csv_text and "slot2.example.xyz" in csv_text

    txt_text, txt_ct, txt_name = render_batch_export(batch, items, fmt=ExportFormat.TXT)
    assert "text/plain" in txt_ct and txt_name.endswith(".txt")
    assert txt_text.splitlines() == ["slot1.example.xyz", "slot2.example.xyz"]


def test_pending_and_explicit_committee_confirmation_accepted_and_rejected(monkeypatch):
    from app.auth import service as auth_service

    audits: list[dict] = []
    monkeypatch.setattr(
        auth_service,
        "audit",
        lambda db, a, act, et, eid, d=None: audits.append({"action": act, "detail": d}),
    )

    t0 = datetime(2026, 6, 2, 11, 0, 0, tzinfo=UTC)
    db = _FakeDB()
    sub = _user(10, "sub1", Role.SUBMITTER)
    rev = _user(11, "rev1", Role.REVIEWER)

    c1 = _cand(1, "acc.example.xyz")
    c2 = _cand(2, "rej.example.xyz")
    batch, items = create_submission_batch(
        db, sub, candidates_override=[c1, c2], skip_db_cooldown_lookup=True, now=t0
    )

    # 1. Tandai PENDING setelah submit manual
    updated = mark_batch_pending(
        db,
        batch,
        items,
        {1: c1, 2: c2},
        sub,
        committee_ref="PORTAL-BATCH-001",
    )
    assert updated == 2
    assert batch.status == "pending"
    assert c1.status == CandidateStatus.PENDING.value
    assert c2.status == CandidateStatus.PENDING.value

    # Reviewer tidak boleh mencatat konfirmasi panitia
    with pytest.raises(SubmissionPermissionError):
        record_committee_confirmation(
            db, c1, items[0], rev, outcome=CommitteeOutcome.ACCEPTED, evidence_note="Bukti portal"
        )

    # Catatan/bukti wajib diisi
    with pytest.raises(SubmissionValidationError):
        record_committee_confirmation(
            db, c1, items[0], sub, outcome=CommitteeOutcome.ACCEPTED, evidence_note="  "
        )

    # 2. Konfirmasi panitia ACCEPTED -> satu-satunya jalur sah ke ACCEPTED
    record_committee_confirmation(
        db,
        c1,
        items[0],
        sub,
        outcome=CommitteeOutcome.ACCEPTED,
        evidence_note="Diterima panitia di portal resmi #991",
        committee_ref="TKT-991",
        now=t0 + timedelta(hours=1),
    )
    assert c1.status == CandidateStatus.ACCEPTED.value
    assert c1.decision_source == "committee"
    assert items[0].item_status == "ACCEPTED"
    assert items[0].committee_ref == "TKT-991"

    # 3. Konfirmasi panitia REJECTED -> ditandai decision_source='committee'
    record_committee_confirmation(
        db,
        c2,
        items[1],
        sub,
        outcome=CommitteeOutcome.REJECTED,
        evidence_note="Ditolak panitia: domain sudah terdaftar sebelumnya",
        committee_ref="TKT-992",
        now=t0 + timedelta(hours=1),
    )
    assert c2.status == CandidateStatus.REJECTED.value
    assert c2.decision_source == "committee"
    assert c2.rejection_reason == "Ditolak panitia: domain sudah terdaftar sebelumnya"
    assert any(a["action"] == "committee.accepted" for a in audits)
    assert any(a["action"] == "committee.rejected" for a in audits)

    # Tidak boleh loncat langsung REVIEWED -> ACCEPTED
    c_unsub = _cand(3, "unsub.example.xyz", status=CandidateStatus.REVIEWED.value)
    fake_item = SimpleNamespace(
        id=99, batch_id=1, candidate_id=3, item_status="SUBMITTED", committee_ref=None
    )
    with pytest.raises(SubmissionValidationError):
        record_committee_confirmation(
            db,
            c_unsub,
            fake_item,
            sub,
            outcome=CommitteeOutcome.ACCEPTED,
            evidence_note="Coba bypass",
        )


def test_phase7_submission_api_routes_and_rbac(monkeypatch):
    from app.auth import service as auth_service
    from app.submission import service as sub_svc

    monkeypatch.setattr(auth_service, "audit", lambda *a, **kw: None)

    c1 = _cand(5, "api-sub.example.xyz", status=CandidateStatus.PENDING.value)
    batch = SubmissionBatch(
        id=1,
        created_by_user_id=10,
        status="pending",
        export_format="csv",
        item_count=1,
        max_batch_size_used=20,
        batch_interval_seconds_used=3,
        config_unverified_notice=CONFIG_UNVERIFIED_NOTICE,
        exported_at=datetime(2026, 6, 2, 10, 0, 0, tzinfo=UTC),
        created_at=datetime(2026, 6, 2, 10, 0, 0, tzinfo=UTC),
    )
    item = SubmissionItem(
        id=1,
        batch_id=1,
        candidate_id=5,
        host_snapshot="api-sub.example.xyz",
        url_snapshot="https://api-sub.example.xyz/",
        item_status="PENDING",
    )

    fake_db = _FakeDB()
    fake_db.objects[(SubmissionBatch, 1)] = batch
    fake_db.objects[(SubmissionItem, 1)] = item
    fake_db.objects[(Candidate, 5)] = c1
    monkeypatch.setattr(fake_db, "scalars", lambda stmt: [item])
    monkeypatch.setattr(sub_svc, "list_submission_queue", lambda db, limit=100: [c1])

    active_user = _user(10, "sub1", Role.SUBMITTER)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: fake_db
    app.dependency_overrides[current_user] = lambda: active_user
    client = TestClient(app)

    # Submitter dapat akses queue, export TXT/CSV, dan konfirmasi panitia
    q_res = client.get("/api/submissions/queue")
    assert q_res.status_code == 200
    assert q_res.json()["config"]["limits_verified"] is False

    exp_res = client.get("/api/submissions/batches/1/export?fmt=txt")
    assert exp_res.status_code == 200
    assert exp_res.text.strip() == "api-sub.example.xyz"

    conf_res = client.post(
        "/api/submissions/items/1/confirm",
        json={
            "outcome": "ACCEPTED",
            "evidence_note": "Konfirmasi portal panitia #44",
            "committee_ref": "P-44",
        },
    )
    assert conf_res.status_code == 200
    assert conf_res.json()["candidate_status"] == "ACCEPTED"
    assert conf_res.json()["decision_source"] == "committee"

    # RBAC: reviewer tidak boleh akses endpoint submission/konfirmasi panitia
    active_user.role = Role.REVIEWER.value
    assert client.get("/api/submissions/queue").status_code == 403
    assert (
        client.post(
            "/api/submissions/items/1/confirm",
            json={"outcome": "ACCEPTED", "evidence_note": "Coba dari reviewer"},
        ).status_code
        == 403
    )
