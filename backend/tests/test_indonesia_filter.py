"""Unit tests untuk Filter Indonesia Only (deteksi target audiens Indonesia)."""

from app.classify import classify_page, detect_indonesia_target
from app.crawler.parser import parse_html
from app.evidence.recorder import build_evidence_bundle, is_reviewable_evidence

ID_JUDOL_COM_HTML = """<!doctype html>
<html lang="id">
<head>
  <title>Slot Gacor Hari Ini &amp; Bandar Togel Terpercaya</title>
  <meta property="og:locale" content="id_ID" />
</head>
<body>
  <h1>Situs Slot Gacor Maxwin Deposit QRIS &amp; DANA 10k</h1>
  <p>Minimal deposit pulsa tanpa potongan via BCA, BRI, BNI, Mandiri. Proses WD kilat 24 jam.</p>
  <a href="/daftar">Daftar Sekarang</a>
  <a href="https://wa.me/628123456789">Hubungi CS</a>
  <form action="/daftar" method="post">
    <input type="text" name="username" />
    <input type="password" name="password" />
    <input type="text" name="no_rek" />
  </form>
</body>
</html>
"""

ID_WITH_EN_LANG_ATTR_HTML = """<!doctype html>
<html lang="en">
<head>
  <title>Situs Slot Gacor Deposit QRIS 10rb</title>
</head>
<body>
  <p>Daftar sekarang dan nikmati deposit DANA, OVO, GoPay tanpa potongan. Bonus new member 100%.</p>
  <a href="/daftar">Daftar</a>
  <a href="/deposit">Deposit</a>
</body>
</html>
"""

FOREIGN_EN_CASINO_HTML = """<!doctype html>
<html lang="en-US">
<head>
  <title>Crypto Casino &amp; Real Money Slots - Instant Withdraw</title>
</head>
<body>
  <h1>Online Casino &amp; Live Betting Sportsbook</h1>
  <p>Claim your $500 USD welcome bonus and deposit bonus today! Fast payout, free spin jackpot.</p>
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

FOREIGN_THAI_CASINO_HTML = """<!doctype html>
<html lang="th">
<head>
  <title>สล็อตเว็บตรง คาสิโนออนไลน์ ฝากถอนไม่มีขั้นต่ำ</title>
</head>
<body>
  <h1>สล็อตแตกง่าย เว็บตรง ไม่ผ่านเอเย่นต์ รองรับ PromptPay THB</h1>
  <p>สมัครสมาชิกวันนี้ รับโบนัสเครดิตฟรี 100% ฝากถอนอัตโนมัติ 24 ชั่วโมง</p>
</body>
</html>
"""

FOREIGN_BRAZIL_CASINO_HTML = """<!doctype html>
<html lang="pt-BR">
<head>
  <title>Cassino Online Brasil - Slots com PIX</title>
</head>
<body>
  <h1>Jogue Slots Online e Deposite via PIX</h1>
  <p>Deposito minimo R$ 10 BRL, saque rapido via PIX, bonus de boas-vindas.</p>
</body>
</html>
"""


def test_parser_extracts_html_lang_and_og_locale():
    parsed = parse_html(ID_JUDOL_COM_HTML, "https://mega88.example.com/")
    assert parsed.html_lang == "id"
    assert parsed.og_locale == "id_ID"


def test_detect_indonesia_target_accepts_id_site_on_global_tld():
    parsed = parse_html(ID_JUDOL_COM_HTML, "https://mega88.example.com/")
    res = detect_indonesia_target(parsed)
    assert res.is_indonesia_target is True
    assert any(s.startswith("payment:") for s in res.indonesia_signals)
    assert "contact:wa_62" in res.indonesia_signals
    assert "locale:id" in res.indonesia_signals


def test_detect_indonesia_target_tolerates_en_html_lang_when_id_content_strong():
    parsed = parse_html(ID_WITH_EN_LANG_ATTR_HTML, "https://slotbaru.example.xyz/")
    res = detect_indonesia_target(parsed)
    assert res.is_indonesia_target is True
    assert any(s.startswith("payment:") for s in res.indonesia_signals)


def test_detect_indonesia_target_rejects_foreign_sites():
    for html, url in (
        (FOREIGN_EN_CASINO_HTML, "https://cryptospin.example.com/"),
        (FOREIGN_THAI_CASINO_HTML, "https://thaislot88.example.com/"),
        (FOREIGN_BRAZIL_CASINO_HTML, "https://brbet.example.com/"),
    ):
        res = detect_indonesia_target(parse_html(html, url))
        assert res.is_indonesia_target is False, f"Expected non-ID for {url}: {res}"


def test_classify_page_with_indonesia_only_filters_non_id_operator():
    parsed_en = parse_html(FOREIGN_EN_CASINO_HTML, "https://cryptospin.example.com/")
    res_filtered = classify_page(parsed_en, indonesia_only=True)
    assert res_filtered.is_indonesia_target is False
    assert res_filtered.filtered_non_indonesia is True
    assert res_filtered.suspected_operator is False
    assert any("[filter:indonesia_only]" in r for r in res_filtered.reasons)

    # Situs Indonesia tetap lolos sebagai suspected_operator
    parsed_id = parse_html(ID_JUDOL_COM_HTML, "https://mega88.example.com/")
    res_id = classify_page(parsed_id, indonesia_only=True)
    assert res_id.is_indonesia_target is True
    assert res_id.filtered_non_indonesia is False
    assert res_id.suspected_operator is True


def test_is_reviewable_evidence_blocks_non_indonesia_when_required():
    parsed_en = parse_html(FOREIGN_EN_CASINO_HTML, "https://cryptospin.example.com/")
    cls_en = classify_page(parsed_en, indonesia_only=True)
    bundle_en = build_evidence_bundle(parsed=parsed_en, classification=cls_en)

    assert bundle_en.is_indonesia_target is False
    assert bundle_en.filtered_non_indonesia is True
    assert (
        is_reviewable_evidence(
            "ok",
            bundle_en.risk_score,
            suspected_operator=bundle_en.suspected_operator,
            min_risk=50.0,
            is_indonesia_target=bundle_en.is_indonesia_target,
            require_indonesia_target=True,
        )
        is False
    )
    # Tanpa filter Indonesia, tetap reviewable bila skor cukup
    assert (
        is_reviewable_evidence(
            "ok",
            bundle_en.risk_score,
            suspected_operator=True,
            min_risk=50.0,
            is_indonesia_target=bundle_en.is_indonesia_target,
            require_indonesia_target=False,
        )
        is True
    )
