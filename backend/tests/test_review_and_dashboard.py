"""Tests Phase 6: review locking, Approve/Reject/Investigate, path guard, API RBAC, Dashboard."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from app.auth.deps import current_user
from app.core.config import Settings
from app.core.status import CandidateStatus
from app.db.models import Role
from app.db.session import get_db
from app.main import create_app
from app.review import (
    ReviewConflictError,
    ReviewDecision,
    ReviewLockError,
    ReviewValidationError,
    acquire_lock,
    release_lock,
    resolve_safe_artifact_path,
    submit_review,
)


class _FakeDB:
    def __init__(self, candidates: dict[int, SimpleNamespace] | None = None) -> None:
        self.candidates = candidates or {}
        self.added: list[object] = []
        self.commits = 0

    def get(self, model, pk):
        return self.candidates.get(pk)

    def add(self, obj: object) -> None:
        self.added.append(obj)

    def flush(self) -> None:
        for idx, obj in enumerate(self.added, start=1):
            if getattr(obj, "id", None) is None:
                obj.id = idx

    def commit(self) -> None:
        self.commits += 1


def _make_candidate(cid: int = 1, status: str = CandidateStatus.EVIDENCE_READY.value):
    now = datetime(2026, 6, 1, 10, 0, 0, tzinfo=UTC)
    return SimpleNamespace(
        id=cid,
        host="slot88.example.xyz",
        registrable_domain="example.xyz",
        first_url="https://slot88.example.xyz/",
        status=status,
        risk_score=82.5,
        version=1,
        locked_by_user_id=None,
        locked_until=None,
        needs_investigation=False,
        decision_source=None,
        rejection_reason=None,
        created_at=now,
        updated_at=now,
    )


def _user(uid: int, name: str, role: Role = Role.REVIEWER):
    return SimpleNamespace(id=uid, name=name, role=role.value, is_active=True)


def test_review_locking_expiry_and_admin_override(monkeypatch):
    from app.auth import service as auth_service

    audits: list[dict] = []
    monkeypatch.setattr(
        auth_service, "audit", lambda db, a, act, et, eid, d=None: audits.append({"action": act})
    )

    t0 = datetime(2026, 6, 1, 10, 0, 0, tzinfo=UTC)
    db = _FakeDB()
    cand = _make_candidate()
    rev_a = _user(1, "revA")
    rev_b = _user(2, "revB")
    admin = _user(3, "admin1", Role.ADMIN)

    acquire_lock(db, cand, rev_a, lease_seconds=60, now=t0)
    assert cand.locked_by_user_id == 1

    # Reviewer B ditolak saat lock masih aktif
    with pytest.raises(ReviewLockError):
        acquire_lock(db, cand, rev_b, now=t0 + timedelta(seconds=30))
    with pytest.raises(ReviewLockError):
        submit_review(
            db, cand, rev_b, decision=ReviewDecision.APPROVE, now=t0 + timedelta(seconds=30)
        )
    with pytest.raises(ReviewLockError):
        release_lock(db, cand, rev_b, now=t0 + timedelta(seconds=30))

    # Admin force override diperbolehkan
    acquire_lock(
        db, cand, admin, force_admin=True, lease_seconds=60, now=t0 + timedelta(seconds=35)
    )
    assert cand.locked_by_user_id == 3

    # Setelah lease habis, Reviewer B bisa mengambil lock
    acquire_lock(db, cand, rev_b, lease_seconds=60, now=t0 + timedelta(seconds=120))
    assert cand.locked_by_user_id == 2
    release_lock(db, cand, rev_b, now=t0 + timedelta(seconds=125))
    assert cand.locked_by_user_id is None
    assert [a["action"] for a in audits] == [
        "review.lock",
        "review.lock",
        "review.lock",
        "review.unlock",
    ]


def test_approve_reject_investigate_and_optimistic_concurrency(monkeypatch):
    from app.auth import service as auth_service

    audits: list[dict] = []
    monkeypatch.setattr(
        auth_service,
        "audit",
        lambda db, a, act, et, eid, d=None: audits.append({"action": act, "detail": d}),
    )

    db = _FakeDB()
    rev_a = _user(1, "revA")

    # 1. Investigate mempertahankan status dan menandai needs_investigation=True
    c1 = _make_candidate(1, CandidateStatus.EVIDENCE_READY.value)
    r_inv = submit_review(
        db,
        c1,
        rev_a,
        decision=ReviewDecision.INVESTIGATE,
        notes="Cek sertifikat SAN lebih lanjut",
        expected_version=1,
    )
    assert c1.status == CandidateStatus.EVIDENCE_READY.value
    assert c1.needs_investigation is True
    assert c1.version == 2
    assert r_inv.decision == "investigate"

    # Version conflict ditolak
    with pytest.raises(ReviewConflictError):
        submit_review(db, c1, rev_a, decision=ReviewDecision.APPROVE, expected_version=1)

    # 2. Approve hanya -> REVIEWED (TIDAK PERNAH ACCEPTED)
    r_app = submit_review(db, c1, rev_a, decision=ReviewDecision.APPROVE, expected_version=2)
    assert c1.status == CandidateStatus.REVIEWED.value
    assert c1.status != CandidateStatus.ACCEPTED.value
    assert c1.needs_investigation is False
    assert c1.decision_source == "reviewer"
    assert c1.version == 3
    assert r_app.to_status == CandidateStatus.REVIEWED.value

    # Tidak boleh approve dari DISCOVERED (lewati analisis/evidence)
    c_raw = _make_candidate(2, CandidateStatus.DISCOVERED.value)
    with pytest.raises(ReviewValidationError):
        submit_review(db, c_raw, rev_a, decision=ReviewDecision.APPROVE)

    # 3. Reject wajib alasan
    c2 = _make_candidate(3, CandidateStatus.EVIDENCE_READY.value)
    with pytest.raises(ReviewValidationError):
        submit_review(db, c2, rev_a, decision=ReviewDecision.REJECT, reason="  ")

    r_rej = submit_review(
        db,
        c2,
        rev_a,
        decision=ReviewDecision.REJECT,
        reason="False positive: portal berita nasional",
    )
    assert c2.status == CandidateStatus.REJECTED.value
    assert c2.decision_source == "reviewer"
    assert c2.rejection_reason == "False positive: portal berita nasional"
    assert r_rej.decision_source == "reviewer"
    assert any(a["action"] == "review.reject" for a in audits)


def test_resolve_safe_artifact_path_blocks_traversal(tmp_path: Path):
    ev_dir = tmp_path / "evidence"
    shot_dir = tmp_path / "screenshots"
    ev_dir.mkdir()
    shot_dir.mkdir()
    ok_file = ev_dir / "shot.png"
    ok_file.write_bytes(b"\x89PNG\r\n\x1a\n")
    outside_file = tmp_path / "secret.txt"
    outside_file.write_text("top-secret", encoding="utf-8")

    st = Settings(evidence_dir=str(ev_dir), screenshot_dir=str(shot_dir))
    assert resolve_safe_artifact_path(str(ok_file), settings=st) == ok_file.resolve()
    assert resolve_safe_artifact_path(str(outside_file), settings=st) is None
    assert resolve_safe_artifact_path(str(ev_dir / ".." / "secret.txt"), settings=st) is None


def test_phase6_api_routes_rbac_and_dashboard_html(tmp_path: Path, monkeypatch):
    from app.auth import service as auth_service
    from app.review import service as review_svc

    monkeypatch.setattr(auth_service, "audit", lambda *a, **kw: None)

    c1 = _make_candidate(10, CandidateStatus.EVIDENCE_READY.value)
    fake_db = _FakeDB({10: c1})
    active_user = _user(1, "rev1", Role.REVIEWER)

    shot = tmp_path / "shot.png"
    shot.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    monkeypatch.setattr(review_svc, "get_latest_screenshot_path", lambda db, cid: shot)
    monkeypatch.setattr(
        review_svc,
        "build_candidate_detail",
        lambda db, cand: {"candidate": {"id": cand.id, "host": cand.host}, "reviews": []},
    )
    monkeypatch.setattr(
        review_svc,
        "compute_metrics",
        lambda db: {
            "total_discovered": 10,
            "acceptance_rate": None,
            "official_results_available": False,
        },
    )
    monkeypatch.setattr(
        review_svc,
        "list_audit_logs",
        lambda db, **kw: [{"id": 1, "action": "review.approve"}],
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: fake_db
    app.dependency_overrides[current_user] = lambda: active_user
    client = TestClient(app)

    # Dashboard HTML disajikan & bebas kata terlarang
    dash = client.get("/dashboard")
    assert dash.status_code == 200
    assert "terbukti judol" not in dash.text.lower()
    assert "JUDOL RADAR" in dash.text

    # Lock -> Approve -> Screenshot -> Metrics -> Audit
    assert client.post("/api/candidates/10/lock").status_code == 200
    res_rev = client.post(
        "/api/candidates/10/review",
        json={"decision": "approve", "expected_version": 1},
    )
    assert res_rev.status_code == 200
    assert res_rev.json()["to_status"] == "REVIEWED"

    res_shot = client.get("/api/candidates/10/screenshot")
    assert res_shot.status_code == 200 and res_shot.content.startswith(b"\x89PNG")

    res_metrics = client.get("/api/metrics")
    assert res_metrics.status_code == 200 and res_metrics.json()["acceptance_rate"] is None

    assert client.get("/api/audit").status_code == 200

    # RBAC: submitter tidak diizinkan akses review/detail/metrics/audit
    active_user.role = Role.SUBMITTER.value
    assert client.post("/api/candidates/10/lock").status_code == 403
    assert client.get("/api/candidates/10/detail").status_code == 403
    assert client.get("/api/metrics").status_code == 403
    assert client.get("/api/audit").status_code == 403


def test_dashboard_ui_renders_and_hides_acceptance_rate_in_real_chromium():
    """Uji nyata Playwright Chromium terhadap halaman /dashboard dengan API termock."""
    html_text = create_app().routes[-1].endpoint().body.decode("utf-8")
    posted_reviews: list[dict] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()

            def _route(route):
                url = route.request.url
                if url.endswith("/dashboard"):
                    route.fulfill(
                        status=200, content_type="text/html; charset=utf-8", body=html_text
                    )
                elif "/api/users/me" in url:
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps({"id": 1, "name": "rev1", "role": "reviewer"}),
                    )
                elif "/api/metrics" in url:
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(
                            {
                                "total_discovered": 15,
                                "unique_candidates": 10,
                                "awaiting_review": 4,
                                "needs_investigation": 1,
                                "approved_internal": 2,
                                "rejected_reviewer": 1,
                                "accepted_committee": 0,
                                "internal_duplicate_rate": 0.333,
                                "acceptance_rate": None,
                                "official_results_available": False,
                            }
                        ),
                    )
                elif "/api/candidates/7/detail" in url:
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(
                            {
                                "candidate": {
                                    "id": 7,
                                    "host": "slot-ui.example.xyz",
                                    "first_url": "https://slot-ui.example.xyz/",
                                    "status": "EVIDENCE_READY",
                                    "risk_score": 88.0,
                                    "version": 2,
                                },
                                "observations": [
                                    {
                                        "source": "crtsh",
                                        "method": "ct_log",
                                        "fetch_status": "ok",
                                        "raw_ref": "https://crt.sh/?id=1",
                                    }
                                ],
                                "evidence": [
                                    {
                                        "kind": "classification",
                                        "payload_json": {
                                            "reasons": ["[+14] Indikator slot gacor"]
                                        },
                                    }
                                ],
                                "latest_bundle": {"extracted_text": "Daftar slot deposit QRIS"},
                                "review_summary": {
                                    "providers": [
                                        {
                                            "name": "Pragmatic Play",
                                            "slug": "pragmatic_play",
                                            "confidence": "high",
                                            "technical_hits": ["asset_domain:pragmaticplay.net"],
                                            "content_hits": [],
                                        }
                                    ],
                                    "provider_highest_confidence": "high",
                                    "rdap": {
                                        "registrar": "NameSilo LLC",
                                        "registered_at": "2026-01-02T00:00:00Z",
                                        "expires_at": "2027-01-02T00:00:00Z",
                                        "statuses": ["clientTransferProhibited"],
                                        "nameservers": ["ns1.dns-parking.com"],
                                        "fetch_status": "ok",
                                    },
                                    "redirect": {
                                        "initial_url": "https://rotator.example/",
                                        "final_url": "https://slot-ui.example.xyz/",
                                        "hop_count": 2,
                                        "crossed_registrable_domain": True,
                                        "domains_visited": [
                                            "rotator.example",
                                            "slot-ui.example.xyz",
                                        ],
                                        "meta_refresh_url": None,
                                    },
                                    "dns": {"a": ["203.0.113.7"], "ns": ["ns1.dns-parking.com"]},
                                    "tls": {
                                        "issuer_cn": "R3",
                                        "issuer_org": "Let's Encrypt",
                                        "not_after": "2027-01-01",
                                        "sha256_fingerprint": "abc123",
                                        "san_domains": ["slot-ui.example.xyz"],
                                        "fetch_status": "ok",
                                    },
                                    "ad_network_domains": ["propellerads.com"],
                                    "ad_landing_leads": ["https://ads-target.example/promo"],
                                    "likely_false_positive": False,
                                    "possible_hijack_victim": False,
                                    "suspected_operator": True,
                                    "priority": "high",
                                },
                                "screenshot_url": None,
                                "infra_relations": [],
                                "infra_disclaimer": "Kesamaan infra adalah petunjuk.",
                                "reviews": [],
                            }
                        ),
                    )
                elif "/api/candidates/7/review" in url:
                    posted_reviews.append(json.loads(route.request.post_data or "{}"))
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps({"to_status": "REVIEWED"}),
                    )
                elif "/api/candidates?" in url:
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(
                            [
                                {
                                    "id": 7,
                                    "host": "slot-ui.example.xyz",
                                    "status": "EVIDENCE_READY",
                                    "risk_score": 88.0,
                                    "version": 2,
                                    "needs_investigation": False,
                                    "locked_by_user_id": None,
                                }
                            ]
                        ),
                    )
                else:
                    route.abort()

            page.route("**/*", _route)
            page.goto("http://dashboard.test/dashboard")
            page.fill("#tokenInput", "jr_testtoken")
            page.click("#connectBtn")
            page.wait_for_selector(".cand-item")

            # Acceptance Rate TIDAK boleh tampil sebelum ada hasil resmi panitia
            metrics_text = page.inner_text("#metricsBar").lower()
            assert "acceptance rate" not in metrics_text
            assert "kandidat unik" in metrics_text

            # Klik kandidat -> Evidence Viewer muncul -> klik Approve
            page.click(".cand-item")
            page.wait_for_selector("#btnApprove")
            assert "slot-ui.example.xyz" in page.inner_text("#detailPane")

            # Data bukti penting harus terlihat reviewer, bukan terkubur di JSON mentah.
            # Playwright inner_text() bisa memotong pane panjang; textContent lebih andal.
            detail_text = page.locator("#detailPane").text_content() or ""
            assert "Provider Fingerprint" in detail_text
            assert "Pragmatic Play" in detail_text
            assert "asset_domain:pragmaticplay.net" in detail_text
            assert "RDAP" in detail_text and "NameSilo LLC" in detail_text
            assert "Redirect" in detail_text and "https://slot-ui.example.xyz/" in detail_text
            assert "DUGAAN OPERATOR" in detail_text

            page.click("#btnApprove")
            page.wait_for_timeout(150)

            assert len(posted_reviews) == 1
            assert posted_reviews[0]["decision"] == "approve"
            assert posted_reviews[0]["expected_version"] == 2
        finally:
            browser.close()
