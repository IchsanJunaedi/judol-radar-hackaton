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
    benign = parse_html(
        "<html><title>Toko Buku</title><body>Buku pelajaran.</body></html>",
        "https://buku.example.id/",
    )
    res = classify_page(benign, source_confidence=ConfidenceLevel.LOW_GENERAL_THREAT_INTEL.value)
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


def test_record_to_db_does_not_promote_failed_crawl_to_evidence_ready(tmp_path: Path):
    """Regresi audit P0 #3: target mati/timeout tidak boleh mengisi antrean review."""

    class _FakeDB:
        def __init__(self) -> None:
            self.added: list[object] = []
            self.commits = 0

        def add(self, obj: object) -> None:
            self.added.append(obj)

        def flush(self) -> None:
            for idx, obj in enumerate(self.added, start=1):
                if getattr(obj, "id", None) is None:
                    obj.id = idx

        def commit(self) -> None:
            self.commits += 1

    parsed = parse_html("<html><body></body></html>", "https://mati-total.example.xyz/")
    bundle = build_evidence_bundle(parsed=parsed, classification=classify_page(parsed))
    recorder = EvidenceRecorder(evidence_dir=tmp_path / "evidence")
    files = recorder.save_to_filesystem(bundle, run_id="run-dead")

    cand = SimpleNamespace(
        id=7,
        host="mati-total.example.xyz",
        status=CandidateStatus.DISCOVERED.value,
        risk_score=None,
        version=1,
    )

    for failed_status in ("timeout", "network_error", "ssrf_blocked", "robots_disallowed"):
        cand.status = CandidateStatus.DISCOVERED.value
        cand.version = 1
        recorder.record_to_db(
            _FakeDB(),
            cand,
            bundle,
            files=files,
            crawl_status=failed_status,
            status_code=None,
        )
        assert cand.status == CandidateStatus.ANALYZED.value, failed_status
        assert cand.version == 2, failed_status

    # Crawl sukses tapi halaman kosong / skor rendah — tetap ANALYZED, bukan antrean review.
    cand.status = CandidateStatus.DISCOVERED.value
    cand.version = 1
    recorder.record_to_db(_FakeDB(), cand, bundle, files=files, crawl_status="ok", status_code=200)
    assert cand.status == CandidateStatus.ANALYZED.value


HIJACK_VICTIM_HTML = """<!doctype html>
<html>
<head><title>Dinas Pendidikan Kabupaten X - Situs Resmi</title>
<meta name="description" content="layanan pendidikan daerah"></head>
<body>
  <h1>Dinas Pendidikan Kabupaten X</h1>
  <form action="/login"><input name="username"><input name="password" type="password">
  <input name="bank"><input name="deposit"></form>
  <div style="position:absolute;left:-9999px">slot gacor gampang menang, situs slot
  deposit pulsa, maxwin hari ini, rtp live, bonus new member, link alternatif</div>
</body>
</html>"""


OPERATOR_WITH_ADS_HTML = """<!doctype html>
<html>
<head><title>DEWA88 Slot Gacor Maxwin Hari Ini</title>
<script src="https://cdn.propellerads.com/x.js"></script></head>
<body>
  <p>Slot gacor gampang menang. Deposit QRIS, deposit dana, bonus new member, rtp live,
  link alternatif, maxwin, scatter hitam, pragmatic play, live casino.</p>
  <a href="/daftar">Daftar</a><a href="/login">Login</a><a href="/promo">Promo</a>
</body>
</html>"""


def test_hijacked_institution_is_victim_not_operator():
    """Regresi audit P0 #5: domain .go.id yang disusupi bukan operator judol."""
    res = classify_page(parse_html(HIJACK_VICTIM_HTML, "https://disdik.x.go.id/slot/"))
    assert res.possible_hijack_victim is True
    assert res.suspected_operator is False
    assert FalsePositiveKind.HIJACK_VICTIM.value in [s.kind.value for s in res.fp_signals]
    assert any("hijack_victim" in r for r in res.reasons)


def test_institution_without_injection_is_not_flagged_as_victim():
    parsed = parse_html(
        "<html><head><title>Dinas Pendidikan</title></head><body>"
        "<p>Portal layanan resmi dinas pendidikan.</p></body></html>",
        "https://disdik.x.go.id/",
    )
    assert classify_page(parsed).possible_hijack_victim is False


def test_operator_with_ad_network_is_still_suspected_operator():
    """Regresi audit P0 #4: popunder/ad network lazim di landing page operator."""
    parsed = parse_html(OPERATOR_WITH_ADS_HTML, "https://dewa88.xyz/")
    ad_rep = analyze_passive_ads(parsed)
    assert ad_rep.publisher_likely is True  # iklan memang terdeteksi
    res = classify_page(parsed, ad_report=ad_rep)
    assert res.likely_false_positive is False
    assert res.suspected_operator is True


def test_hidden_injection_text_is_separate_evidence_and_flags_hijack():
    """Regresi P1 #8: teks judol yang disembunyikan CSS tidak boleh dianggap teks terlihat."""
    html = """<!doctype html><html><head><title>Portal Desa Sukamaju</title></head><body>
    <p>Selamat datang di portal resmi desa.</p>
    <div style="display:none">slot gacor maxwin rtp live link alternatif</div>
    </body></html>"""
    parsed = parse_html(html, "https://desa-sukamaju.desa.id/")
    assert "slot gacor" in parsed.hidden_text
    assert "Portal Desa Sukamaju" in parsed.visible_text

    res = classify_page(parsed)
    hidden_codes = [h.code for h in res.positive_signals]
    assert "structure_hidden_injection" in hidden_codes


def test_hidden_injection_on_institution_flags_hijack_victim():
    html = """<!doctype html><html><head><title>Dinas Pendidikan</title></head><body>
    <p>Portal layanan pendidikan.</p>
    <span style="position:absolute;left:-9999px">situs slot deposit pulsa maxwin</span>
    </body></html>"""
    res = classify_page(parse_html(html, "https://disdik.x.go.id/"))
    assert res.possible_hijack_victim is True
    assert res.suspected_operator is False


def test_business_subpath_seo_hijack_marked_as_victim():
    from app.classify import classify_page
    from app.crawler.parser import parse_html

    html = """
    <html><head><title>Situs Mahjong Slot Gacor Hari Ini</title></head><body>
      <p>Link slot gacor maxwin dan daftar rtp live pragmatic play hari ini.</p>
    </body></html>
    """
    parsed = parse_html(html, "https://parisnails.example.com/pricing")
    cls = classify_page(parsed)
    assert cls.possible_hijack_victim is True
    assert cls.suspected_operator is False


def test_onclick_and_data_href_links_extracted():
    html = """
    <html><body>
      <button onclick="window.open('https://mirror-slot88.example.com/daftar')">Daftar</button>
      <div data-href="https://alt-togel.example.net/login">Login</div>
    </body></html>
    """
    parsed = parse_html(html, "https://landing.example.org/")
    urls = {lk.url for lk in parsed.links}
    assert "https://mirror-slot88.example.com/daftar" in urls
    assert "https://alt-togel.example.net/login" in urls


def test_parked_or_coming_soon_reduces_fake_high_score():
    html = """
    <html><head><title>Coming Soon</title></head><body>
      <h1>Coming Soon</h1>
      <p>Slot gacor maxwin deposit qris 4d</p>
    </body></html>
    """
    cls = classify_page(parse_html(html, "https://dragon222slot10.com/"))
    assert FalsePositiveKind.PARKED_OR_ERROR.value in cls.false_positive_kinds
    assert cls.risk_score < 50.0


def test_cloudflare_challenge_on_gambling_domain_not_zero():
    html = "<html><head><title>Just a moment...</title></head><body>Checking your browser before accessing.</body></html>"
    cls = classify_page(parse_html(html, "https://jptotolink10.com/"))
    assert cls.risk_score >= 28.0
    assert any("Cloudflare/WAF" in r for r in cls.reasons)


def test_maybe_auto_approve_candidate_strict_rules():
    from types import SimpleNamespace
    from app.core.config import Settings
    from app.crawler.http_crawler import CrawlFetchStatus
    from app.workers.leads import maybe_auto_approve_candidate

    class _DummyDB:
        def commit(self) -> None:
            pass

    st = Settings(auto_approve_min_risk_score=70.0)
    db = _DummyDB()

    # 1. Pure judol operator >= 70 + HTTP 200 -> auto-approved to REVIEWED
    cls_ok = classify_page(parse_html(OPERATOR_ID_HTML, "https://slotgacor88.example.xyz/"))
    cand_ok = SimpleNamespace(host="slotgacor88.example.xyz", status="EVIDENCE_READY", decision_source=None, needs_investigation=False, version=1)
    out_ok = SimpleNamespace(fetch=SimpleNamespace(fetch_status=CrawlFetchStatus.OK, status_code=200), classification=cls_ok)
    assert maybe_auto_approve_candidate(db, cand_ok, out_ok, settings=st) is True
    assert cand_ok.status == "REVIEWED"
    assert cand_ok.decision_source == "auto_engine"

    # 2. Hijacked business domain -> NOT auto-approved (stays EVIDENCE_READY)
    hijack_html = "<html><head><title>Situs Mahjong Slot Gacor</title></head><body><p>Link slot gacor maxwin daftar rtp live pragmatic play deposit qris.</p></body></html>"
    cls_hijack = classify_page(parse_html(hijack_html, "https://parisnails.example.com/pricing"))
    cand_hijack = SimpleNamespace(host="parisnails.example.com", status="EVIDENCE_READY", decision_source=None, needs_investigation=False, version=1)
    out_hijack = SimpleNamespace(fetch=SimpleNamespace(fetch_status=CrawlFetchStatus.OK, status_code=200), classification=cls_hijack)
    assert maybe_auto_approve_candidate(db, cand_hijack, out_hijack, settings=st) is False
    assert cand_hijack.status == "EVIDENCE_READY"
