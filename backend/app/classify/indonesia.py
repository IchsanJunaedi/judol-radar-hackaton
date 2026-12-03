"""Detektor target audiens Indonesia untuk menyaring situs judol non-Indonesia.

Prinsip:
- JANGAN menyaring berdasarkan TLD `.id` atau GeoIP server (mayoritas situs judol Indonesia
  memakai TLD global `.com`/`.xyz`/`.net` dan server luar negeri/Cloudflare).
- Gunakan sinyal konten: metode pembayaran/mata uang lokal (QRIS/DANA/OVO/BCA/IDR/Rp),
  kontak +62, metadata bahasa (`lang="id"`/`og:locale=id_ID`), kosakata/istilah judol Indonesia,
  serta penolakan aksara/mata uang asing dominan.
"""

import re
from dataclasses import dataclass, field

from app.crawler.parser import ParsedPage

_ID_LOCALES = frozenset({"id", "id-id", "id_id", "in", "in-id", "in_id"})

_FOREIGN_NON_EN_PREFIXES = (
    "th",
    "vi",
    "zh",
    "ja",
    "ko",
    "ru",
    "pt",
    "es",
    "de",
    "fr",
    "ar",
    "hi",
    "tl",
    "ms",
    "tr",
    "pl",
    "uk",
    "it",
    "nl",
)

# Pembayaran & mata uang lokal Indonesia (sinyal terkuat)
_ID_PAYMENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("qris", re.compile(r"\bqris\b", re.IGNORECASE)),
    ("dana", re.compile(r"\b(?:deposit|depo|via|pakai|bayar|ewallet|e-wallet)?\s*dana\b", re.IGNORECASE)),
    ("ovo", re.compile(r"\bovo\b", re.IGNORECASE)),
    ("gopay", re.compile(r"\bgopay\b", re.IGNORECASE)),
    ("linkaja", re.compile(r"\blinkaja\b", re.IGNORECASE)),
    ("shopeepay", re.compile(r"\bshopeepay\b", re.IGNORECASE)),
    ("deposit_pulsa", re.compile(r"\b(?:deposit|depo)\s+pulsa\b|\bpulsa\s+(?:telkomsel|xl|axis|tri|indosat)\b", re.IGNORECASE)),
    ("tanpa_potongan", re.compile(r"\btanpa\s+potongan\b", re.IGNORECASE)),
    ("bank_lokal", re.compile(r"\b(?:bca|bri|bni|mandiri|bsi|cimb\s*niaga|danamon|seabank|bank\s*jago)\b", re.IGNORECASE)),
    ("currency_idr", re.compile(r"\bidr\b|\brupiah\b|\brp\.?\s?\d", re.IGNORECASE)),
    ("nominal_id", re.compile(r"\b(?:depo|deposit|minimal\s+depo(?:sit)?)\s*(?:5k|10k|15k|20k|25k|50k|5rb|10rb|20rb)\b", re.IGNORECASE)),
)

# Kontak lokal Indonesia (+62 / wa.me/62)
_ID_CONTACT_RE = re.compile(
    r"wa\.me/62\d{7,13}|phone=62\d{7,13}|\+62[\s\-]?8\d{7,12}",
    re.IGNORECASE,
)

# Frasa judol khas Indonesia
_ID_GAMBLING_PHRASES: tuple[str, ...] = (
    "slot gacor",
    "situs slot",
    "judi online",
    "bandar togel",
    "togel online",
    "toto gelap",
    "daftar slot",
    "login slot",
    "link alternatif",
    "bocoran rtp",
    "scatter hitam",
    "taruhan bola",
    "sabung ayam",
    "bola tangkas",
    "wd kilat",
    "proses wd",
    "withdraw cepat",
    "minimal deposit",
    "bonus new member",
    "bonus rollingan",
    "cashback mingguan",
    "judol",
    "situs resmi",
    "situs terpercaya",
)

# Field form operasional berbahasa Indonesia
_ID_FORM_FIELDS = frozenset(
    {"rekening", "no_rek", "norek", "nomor_rekening", "nama_rekening", "telepon", "no_hp"}
)

# Kata umum / UI bahasa Indonesia untuk membedakan teks ID vs EN
_ID_STOPWORDS_RE = re.compile(
    r"\b(?:daftar|masuk|situs|terpercaya|resmi|hari\s+ini|sekarang|minimal|terbaik|"
    r"terbesar|indonesia|permainan|pemain|kemenangan|pelayanan|tanpa|dengan|untuk|"
    r"yang|dan|atau|hanya|disini|di\s+sini|selamat\s+datang|akun|rekening)\b",
    re.IGNORECASE,
)

# Mata uang / payment rails asing (sinyal non-Indonesia)
_FOREIGN_PAYMENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("currency_usd", re.compile(r"\busd\b|us\$\s?\d", re.IGNORECASE)),
    ("currency_eur", re.compile(r"\beur\b|€\s?\d", re.IGNORECASE)),
    ("currency_gbp", re.compile(r"\bgbp\b|£\s?\d", re.IGNORECASE)),
    ("currency_brl_pix", re.compile(r"\bbrl\b|r\$\s?\d|\bpix\b", re.IGNORECASE)),
    ("currency_thb", re.compile(r"\bthb\b|฿\s?\d|\bpromptpay\b", re.IGNORECASE)),
    ("currency_vnd", re.compile(r"\bvnd\b|₫\s?\d", re.IGNORECASE)),
    ("currency_myr", re.compile(r"\bmyr\b|\brm\s?\d", re.IGNORECASE)),
    ("currency_php", re.compile(r"\bphp\b|₱\s?\d|\bgcash\b|\bpaymaya\b", re.IGNORECASE)),
    ("currency_inr", re.compile(r"\binr\b|₹\s?\d|\bupi\b|\bpaytm\b", re.IGNORECASE)),
    ("currency_aud_cad", re.compile(r"\baud\b|\bcad\b|\binterac\b", re.IGNORECASE)),
)

# Aksara non-Latin (CJK, Thai, Cyrillic, Arab, Devanagari, Hangul, Kana)
_NON_LATIN_RE = re.compile(
    r"[\u0400-\u04ff\u0600-\u06ff\u0900-\u097f\u0e00-\u0e7f"
    r"\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]"
)

_ID_TARGET_THRESHOLD = 3.0


@dataclass(frozen=True)
class IndonesiaTargetResult:
    """Hasil deteksi apakah halaman menyasar audiens Indonesia."""

    is_indonesia_target: bool
    score: float
    indonesia_signals: list[str] = field(default_factory=list)
    non_indonesia_signals: list[str] = field(default_factory=list)


def _normalize_locale(raw: str | None) -> str:
    return (raw or "").strip().lower().replace("_", "-")


def detect_indonesia_target(parsed: ParsedPage) -> IndonesiaTargetResult:
    """Evaluasi apakah halaman menyasar pengguna Indonesia berbasis konten & sinyal lokal."""
    id_signals: list[str] = []
    non_id_signals: list[str] = []
    score = 0.0

    # 1. Metadata locale (<html lang> & og:locale)
    locales = [
        _normalize_locale(parsed.html_lang),
        _normalize_locale(parsed.og_locale),
    ]
    matched_id_locale = False
    for loc in locales:
        if not loc:
            continue
        if loc in _ID_LOCALES or loc.startswith("id-"):
            if not matched_id_locale:
                score += 3.0
                id_signals.append(f"locale:{loc}")
                matched_id_locale = True
        elif any(loc == p or loc.startswith(f"{p}-") for p in _FOREIGN_NON_EN_PREFIXES):
            sig = f"locale:{loc}"
            if sig not in non_id_signals:
                score -= 2.5
                non_id_signals.append(sig)
        elif loc == "en" or loc.startswith("en-"):
            # Banyak situs judol ID memakai template dengan lang="en", jadi penalti ringan saja.
            sig = f"locale:{loc}"
            if sig not in non_id_signals:
                score -= 0.5
                non_id_signals.append(sig)

    # Gabungkan teks relevan halaman
    link_texts = " ".join(
        f"{lnk.text} {lnk.image_alt or ''} {lnk.url}" for lnk in parsed.links[:100]
    )
    corpus = " ".join(
        part
        for part in (
            parsed.title,
            parsed.meta_description,
            parsed.visible_text,
            parsed.hidden_text,
            link_texts,
        )
        if part
    )
    corpus_lower = corpus.lower()

    # 2. Pembayaran & mata uang lokal Indonesia
    payment_hits: list[str] = []
    for label, pattern in _ID_PAYMENT_PATTERNS:
        if pattern.search(corpus):
            payment_hits.append(label)
            if len(payment_hits) <= 3:
                score += 3.5
            id_signals.append(f"payment:{label}")

    # 3. Kontak lokal (+62 / wa.me/62)
    if _ID_CONTACT_RE.search(corpus):
        score += 3.0
        id_signals.append("contact:wa_62")

    # 4. TLD .id sebagai penguat tambahan (bukan syarat wajib)
    if parsed.base_host and parsed.base_host.lower().endswith(".id"):
        score += 2.0
        id_signals.append("tld:.id")

    # 5. Frasa judol khas Indonesia
    phrase_hits = [p for p in _ID_GAMBLING_PHRASES if p in corpus_lower]
    if phrase_hits:
        score += min(6.0, 2.0 * len(phrase_hits))
        id_signals.append("id_phrase:" + ",".join(phrase_hits[:4]))

    # 6. Field form operasional berbahasa Indonesia
    form_fields = {
        name.strip().lower()
        for form in parsed.forms
        for name in form.input_names
    }
    matched_id_fields = sorted(form_fields & _ID_FORM_FIELDS)
    if matched_id_fields:
        score += 2.5
        id_signals.append("id_form:" + ",".join(matched_id_fields[:3]))

    # 7. Stopword / kosakata UI bahasa Indonesia
    stopword_matches = {m.group(0).lower() for m in _ID_STOPWORDS_RE.finditer(corpus_lower)}
    if len(stopword_matches) >= 3:
        score += 2.5
        id_signals.append(f"lang:id_text({len(stopword_matches)})")
    elif len(stopword_matches) >= 1:
        score += 1.0

    # 8. Sinyal negatif: aksara non-Latin dominan
    non_latin_chars = len(_NON_LATIN_RE.findall(corpus))
    alpha_chars = sum(1 for ch in corpus if ch.isalpha())
    if non_latin_chars >= 25 and alpha_chars > 0 and (non_latin_chars / alpha_chars) >= 0.15:
        score -= 5.0
        non_id_signals.append(f"script:non_latin({non_latin_chars})")

    # 9. Sinyal negatif: mata uang / payment rails asing (hanya penalti kuat bila tidak ada payment ID)
    foreign_pay_hits: list[str] = []
    for label, pattern in _FOREIGN_PAYMENT_PATTERNS:
        if pattern.search(corpus):
            foreign_pay_hits.append(label)
            non_id_signals.append(f"foreign_payment:{label}")
    if foreign_pay_hits:
        penalty_per_hit = 1.5 if payment_hits else 3.0
        score -= min(6.0, penalty_per_hit * len(foreign_pay_hits))

    score = round(score, 2)
    is_id = score >= _ID_TARGET_THRESHOLD and bool(id_signals)
    return IndonesiaTargetResult(
        is_indonesia_target=is_id,
        score=score,
        indonesia_signals=id_signals,
        non_indonesia_signals=non_id_signals,
    )
