"""Unit tests Phase 5: rules ID+EN, FP detector (5 kategori), risk scorer, & EvidenceRecorder."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from app.ads.analyzer import analyze_passive_ads
from app.classify import FalsePositiveKind, PriorityBand, classify_page
from app.core.status import CandidateStatus
from app.crawler.parser import parse_html
from app.crawler.redirect import analyze_redirects
from app.crawler.safe_fetch import RedirectHop
from app.discovery.base import ConfidenceLevel
from app.evidence import EvidenceRecorder, build_evidence_bundle
from app.infra.asn_collector import AsnReport
from app.infra.dns_collector import DnsReport
from app.infra.rdap_collector import RdapReport
from app.infra.tls_collector import TlsReport

OPERATOR_ID_HTML = """<!doctype html>
<html>
<head>
  <title>Situs Slot Gacor Maxwin & Bandar Togel Deposit Pulsa Tanpa Potongan</title>
  <meta
    name="description"
    content="Daftar slot online deposit QRIS dan DANA 10k, RTP live hari ini."
  >
</head>
<body>
  <h1>Slot Gacor Pragmatic Play &amp; PG Soft</h1>
  <p>Minimal deposit pulsa atau deposit dana 10k, bonus new member 100%, withdraw cepat 24 jam.</p>
  <nav>
    <a href="/daftar">Daftar</a>
    <a href="/login">Login</a>
    <a href="/deposit">Deposit</a>
    <a href="/rtp">RTP Live</a>
    <a href="https://wa.me/62812345678">Livechat CS</a>
  </nav>
  <form action="/register" method="post">
    <input type="text" name="username" />
    <input type="password" name="password" />
    <input type="text" name="bank" />
    <input type="text" name="no_rek" />
    <input type="text" name="referral" />
  </form>
</body>
</html>
"""

OPERATOR_EN_HTML = """<!doctype html>
<html>
<head>
  <title>Crypto Casino &amp; Real Money Slots - Instant Withdraw</title>
</head>
<body>
  <h1>Online Casino &amp; Live Betting Sportsbook</h1>
  <p>Claim your welcome bonus and deposit bonus today! Fast payout, free spin jackpot.</p>
  <a href="/register">Register</a>
  <a href="/login">Login</a>
  <a href="/deposit">Deposit</a>
  <form action="/signup" method="post">
    <input type="text" name="username" />
    <input type="password" name="password" />
    <input type="number" name="deposit" />
  </form>
</body>
</html>
"""

NEWS_FP_HTML = """<!doctype html>
<html>
<head>
  <title>Bareskrim dan Satgas Judol Bongkar Jaringan Slot Gacor dan Togel</title>
  <meta name="description" content="Berita terkini pemberantasan judi online oleh polisi.">
</head>
<body>
  <article>
    <p>Redaksi — Wartawan melaporkan Bareskrim dan Satgas Judol menetapkan 5 tersangka
    dalam kasus pemberantasan judi online bermodus slot gacor dan deposit pulsa.
    Komdigi memblokir ribuan situs terkait. Baca juga laporan polisi lainnya.</p>
  </article>
</body>
</html>
"""

EDU_GOV_FP_HTML = """<!doctype html>
<html>
<head>
  <title>Edukasi Bahaya Judi Online dan Pencegahan Kecanduan — Stop Judol</title>
</head>
<body>
  <h1>Literasi Digital: Dampak Negatif Judi Online</h1>
  <p>Kementerian mengajak masyarakat stop judol, memahami bahaya judi online seperti slot gacor
  dan togel, serta memanfaatkan layanan konseling kecanduan dan lapor aduan resmi.</p>
</body>
</html>
"""

FORUM_FP_HTML = """<!doctype html>
<html>
<head>
  <title>Thread Forum Diskusi: Kenapa iklan slot gacor makin banyak?</title>
</head>
<body>
  <p>Forum diskusi tanya jawab komunitas. Postingan ini memiliki 42 balasan dan komentar
  dari anggota yang mengeluhkan spam link judol dan togel di komentar video.</p>
</body>
</html>
"""

REVIEW_FP_HTML = """<!doctype html>
<html>
<head>
  <title>Riset Keamanan OSINT: Cara Mengenali Infrastruktur Situs Slot Gacor</title>
</head>
<body>
  <p>Artikel threat intelligence dan analisis keamanan ini membahas indikator kompromi
  dan pola redirect situs judi online seperti deposit pulsa sebagai bahan investigasi digital.</p>
</body>
</html>
"""

PUBLISHER_FP_HTML = """<!doctype html>
<html>
<head>
  <title>Resep Masakan Nusantara Sederhana</title>
</head>
<body>
  <h1>Cara Membuat Soto Ayam Lamongan</h1>
  <p>Artikel kuliner rumahan yang enak dan mudah dibuat untuk keluarga.</p>
  <script src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js"></script>
  <div class="sidebar-banner">
    <a href="https://slot88-promo.example.xyz/daftar?aff_id=1">
      <img src="https://img.example.id/ad.png" alt="Slot Gacor" width="300" height="250" />
    </a>
  </div>
</body>
</html>
"""


def test_classify_id_and_en_suspected_operators():
    parsed_id = parse_html(OPERATOR_ID_HTML, "https://slotgacor88.example.xyz/")
    redirects = analyze_redirects(
        "https://rotator.example.org/",
        "https://slotgacor88.example.xyz/",
        [
            RedirectHop(
                url="https://rotator.example.org/",
                status_code=302,
                location="https://slotgacor88.example.xyz/",
                resolved_ip="93.184.216.34",
            )
        ],
    )
    res_id = classify_page(parsed_id, redirects=redirects)

    assert res_id.priority == PriorityBand.HIGH
    assert res_id.risk_score >= 70.0
    assert res_id.suspected_operator is True
    assert res_id.likely_false_positive is False
    assert len(res_id.reasons) >= 3
    # Aturan domain #2: dilarang menyebut "valid" atau "terbukti judol"
    joined = " ".join(res_id.reasons + [res_id.disclaimer]).lower()
    assert "terbukti judol" not in joined
    assert "valid" not in joined

    parsed_en = parse_html(OPERATOR_EN_HTML, "https://cryptospin.example.com/")
    res_en = classify_page(parsed_en)
    assert res_en.risk_score >= 60.0
    assert res_en.suspected_operator is True
    assert res_en.likely_false_positive is False


def test_false_positive_detectors_reduce_scores_for_all_5_categories():
    # 1. Berita
    res_news = classify_page(parse_html(NEWS_FP_HTML, "https://berita.example.id/polisi-judol"))
    assert FalsePositiveKind.NEWS_MEDIA.value in res_news.false_positive_kinds
    assert res_news.likely_false_positive is True
    assert res_news.suspected_operator is False
    assert res_news.priority == PriorityBand.LOW

    # 2. Edukasi / Pemerintah (.go.id)
    res_edu = classify_page(parse_html(EDU_GOV_FP_HTML, "https://literasi.komdigi.go.id/stop"))
    assert FalsePositiveKind.EDUCATION_GOVERNMENT.value in res_edu.false_positive_kinds
    assert res_edu.likely_false_positive is True
    assert res_edu.risk_score < 20.0

    # 3. Forum
    res_forum = classify_page(parse_html(FORUM_FP_HTML, "https://www.reddit.com/r/indonesia/123"))
    assert FalsePositiveKind.FORUM_DISCUSSION.value in res_forum.false_positive_kinds
    assert res_forum.likely_false_positive is True

    # 4. Review / Riset keamanan
    res_rev = classify_page(parse_html(REVIEW_FP_HTML, "https://secblog.example.org/osint-judol"))
    assert FalsePositiveKind.REVIEW_ANALYSIS.value in res_rev.false_positive_kinds
    assert res_rev.likely_false_positive is True

    # 5. Penayang iklan (publisher != operator)
    parsed_pub = parse_html(PUBLISHER_FP_HTML, "https://resep.example.id/soto")
    ad_rep = analyze_passive_ads(parsed_pub)
    res_pub = classify_page(parsed_pub, ad_report=ad_rep)
    assert FalsePositiveKind.AD_PUBLISHER.value in res_pub.false_positive_kinds
    assert res_pub.likely_false_positive is True
    assert res_pub.risk_score == 0.0


def test_low_confidence_threat_intel_does_not_inflate_score():
    benign = parse_html("<html><title>Toko Buku</title><body>Buku pelajaran.</body></html>", "https://buku.example.id/")
    res = classify_page(
        benign, source_confidence=ConfidenceLevel.LOW_GENERAL_THREAT_INTEL.value
    )
    assert res.risk_score == 0.0
    assert any("confidence rendah" in r.lower() for r in res.reasons)


def test_evidence_recorder_filesystem_and_db_state_transitions(tmp_path: Path, monkeypatch):
    parsed = parse_html(OPERATOR_ID_HTML, "https://slotgacor88.example.xyz/")
    cls = classify_page(parsed)
    fake_shot = tmp_path / "raw_shot.png"
    fake_shot.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)

    bundle = build_evidence_bundle(
        parsed=parsed,
        classification=cls,
        raw_html=OPERATOR_ID_HTML,
        screenshot_path=str(fake_shot),
        discovery_source="crtsh",
        discovery_method="ct_log",
        dns=DnsReport(
            host="slotgacor88.example.xyz",
            registrable_domain="example.xyz",
            a=["198.51.100.5"],
        ),
        asns=[AsnReport(ip="198.51.100.5", asn="AS64512", as_name="TEST-AS")],
        rdap=RdapReport(registrable_domain="example.xyz", registrar="Test Registrar"),
        tls=TlsReport(host="slotgacor88.example.xyz", sha256_fingerprint="abc123"),
    )

    recorder = EvidenceRecorder(evidence_dir=tmp_path / "evidence")
    files = recorder.save_to_filesystem(bundle, run_id="run-001")

    bundle_path = Path(files.bundle_json_path)
    assert bundle_path.is_file()
    assert files.bundle_sha256 == hashlib.sha256(bundle_path.read_bytes()).hexdigest()
    assert files.screenshot_path is not None and Path(files.screenshot_path).is_file()
    assert files.html_path is not None and Path(files.html_path).is_file()
    assert files.text_path is not None and Path(files.text_path).is_file()

    saved_json = json.loads(bundle_path.read_text(encoding="utf-8"))
    assert saved_json["candidate_host"] == "slotgacor88.example.xyz"
    assert saved_json["risk_score"] == cls.risk_score
    assert saved_json["discovery_source"] == "crtsh"

    # Uji record_to_db + transisi state machine + audit log tanpa PostgreSQL
    added_rows: list[object] = []
    audited: list[dict] = []

    class _FakeDB:
        def __init__(self) -> None:
            self.commits = 0

        def add(self, obj: object) -> None:
            added_rows.append(obj)

        def flush(self) -> None:
            for idx, obj in enumerate(added_rows, start=1):
                if getattr(obj, "id", None) is None:
                    obj.id = idx

        def commit(self) -> None:
            self.commits += 1

    from app.auth import service as auth_service

    monkeypatch.setattr(
        auth_service,
        "audit",
        lambda db, actor, action, etype, eid, detail: audited.append(
            {"action": action, "eid": eid, "detail": detail}
        ),
    )

    cand = SimpleNamespace(
        id=42,
        host="slotgacor88.example.xyz",
        status=CandidateStatus.DISCOVERED.value,
        risk_score=None,
        version=1,
    )
    fake_db = _FakeDB()
    run, ev_rows = recorder.record_to_db(
        fake_db,
        cand,
        bundle,
        files=files,
        status_code=200,
        engine="playwright",
        resolved_ip="198.51.100.5",
        elapsed_ms=420,
    )

    assert run.candidate_id == 42 and run.engine == "playwright"
    assert len(ev_rows) >= 5  # classification, snapshot_bundle, screenshot, html, text, infra_intel
    assert cand.risk_score == cls.risk_score
    assert cand.status == CandidateStatus.EVIDENCE_READY.value
    assert cand.status != CandidateStatus.ACCEPTED.value
    assert cand.version == 3  # DISCOVERED->ANALYZED->EVIDENCE_READY
    assert len(audited) == 2
    assert fake_db.commits == 1
