"""Aturan indikator judol (ID + EN) dan sinyal struktur halaman untuk prioritas investigasi."""

import re
from dataclasses import dataclass

from app.crawler.parser import ParsedPage
from app.crawler.redirect import RedirectSummary


@dataclass(frozen=True)
class SignalHit:
    code: str
    category: str  # gambling_core | transactional_ops | domain_url | page_structure
    weight: float
    evidence: str
    description: str


# Frasa kuat (ID + EN) terkait operasional judi online
_CORE_GAMBLING_PHRASES: tuple[tuple[str, float], ...] = (
    ("slot gacor", 14.0),
    ("situs slot", 12.0),
    ("judi online", 10.0),
    ("bandar togel", 14.0),
    ("togel online", 12.0),
    ("toto gelap", 10.0),
    ("rtp live", 11.0),
    ("rtp slot", 11.0),
    ("maxwin", 10.0),
    ("scatter hitam", 10.0),
    ("pragmatic play", 9.0),
    ("pg soft", 9.0),
    ("mahjong ways", 9.0),
    ("link alternatif", 8.0),
    ("daftar slot", 12.0),
    ("login slot", 11.0),
    ("taruhan bola", 11.0),
    ("sbobet", 11.0),
    ("sabung ayam", 10.0),
    ("live casino", 10.0),
    ("poker online", 10.0),
    ("dominoqq", 11.0),
    ("bandarq", 11.0),
    ("idn poker", 10.0),
    ("bola tangkas", 10.0),
    ("online casino", 10.0),
    ("slot machine", 8.0),
    ("sportsbook", 9.0),
    ("live betting", 10.0),
    ("real money slots", 12.0),
    ("crypto casino", 10.0),
    ("casino bonus", 9.0),
    ("gambling site", 9.0),
    ("togel", 7.0),
    ("judol", 6.0),
)

# Indikator transaksional / promosi operasional (ID + EN)
_TRANSACTIONAL_PHRASES: tuple[tuple[str, float], ...] = (
    ("deposit pulsa", 12.0),
    ("deposit dana", 12.0),
    ("deposit ovo", 11.0),
    ("deposit gopay", 11.0),
    ("deposit qris", 12.0),
    ("depo 10k", 11.0),
    ("depo 5k", 11.0),
    ("slot depo", 12.0),
    ("minimal deposit", 9.0),
    ("tanpa potongan", 8.0),
    ("withdraw cepat", 10.0),
    ("wd kilat", 10.0),
    ("proses wd", 9.0),
    ("bonus new member", 11.0),
    ("bonus rollingan", 10.0),
    ("cashback mingguan", 9.0),
    ("bonus referral", 8.0),
    ("free spin", 7.0),
    ("instant withdraw", 9.0),
    ("fast payout", 8.0),
    ("deposit bonus", 9.0),
    ("welcome bonus", 7.0),
    ("turnover", 6.0),
)

_DOMAIN_TOKENS = (
    "slot",
    "gacor",
    "togel",
    "toto",
    "maxwin",
    "casino",
    "poker",
    "sbobet",
    "bet",
    "depo",
    "rtp",
    "domino",
    "jackpot",
    "judol",
    "hoki",
)

_OP_FORM_FIELDS = {
    "username",
    "user",
    "password",
    "pass",
    "bank",
    "rekening",
    "no_rek",
    "norek",
    "account_number",
    "referral",
    "ref",
    "nominal",
    "deposit",
    "withdraw",
    "pin",
    "whatsapp",
    "telepon",
}

_OP_LINK_HINTS = (
    "daftar",
    "register",
    "signup",
    "login",
    "masuk",
    "deposit",
    "withdraw",
    "rtp",
    "promo",
    "bonus",
    "livechat",
    "wa.me",
    "t.me",
)

_WORD_BOUNDARY_CACHE: dict[str, re.Pattern[str]] = {}
_DOMAIN_TOKEN_CACHE: dict[str, re.Pattern[str]] = {}
# Pemisah label domain / segmen path. Token harus utuh di antara pemisah ini.
_DOMAIN_TOKEN_SEP = ".-_/?&=#:%"


def _phrase_in_text(phrase: str, text_lower: str) -> bool:
    pat = _WORD_BOUNDARY_CACHE.get(phrase)
    if pat is None:
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])")
        _WORD_BOUNDARY_CACHE[phrase] = pat
    return pat.search(text_lower) is not None


def _has_domain_token(token: str, host_url_lower: str) -> bool:
    """True bila `token` muncul sebagai bagian utuh label domain/segmen URL.

    `slot-gacor.xyz` cocok untuk "slot"; `slot88.com` juga cocok (pola brand+angka yang
    lazim dipakai operator); tetapi `alphabet.com` TIDAK cocok untuk "bet".
    """
    pat = _DOMAIN_TOKEN_CACHE.get(token)
    if pat is None:
        sep = re.escape(_DOMAIN_TOKEN_SEP)
        # Harus dimulai di awal/tepat setelah pemisah; boleh diikuti akhir, pemisah,
        # atau angka (mis. slot88, dewa88, togel999).
        pat = re.compile(rf"(?:^|[{sep}]){re.escape(token)}(?:$|[{sep}]|\d)")
        _DOMAIN_TOKEN_CACHE[token] = pat
    return pat.search(host_url_lower) is not None


def evaluate_positive_signals(
    parsed: ParsedPage,
    redirects: RedirectSummary | None = None,
) -> list[SignalHit]:
    """Evaluasi indikator kata kunci (ID+EN), domain/URL, dan struktur halaman secara rule-based."""
    hits: list[SignalHit] = []
    title_meta = f"{parsed.title} {parsed.meta_description}".lower()
    full_text = f"{parsed.title} {parsed.meta_description} {parsed.visible_text}".lower()

    # 1. Core gambling phrases
    for phrase, weight in _CORE_GAMBLING_PHRASES:
        if _phrase_in_text(phrase, full_text):
            in_head = _phrase_in_text(phrase, title_meta)
            bonus = 3.0 if in_head else 0.0
            hits.append(
                SignalHit(
                    code=f"kw_core:{phrase.replace(' ', '_')}",
                    category="gambling_core",
                    weight=weight + bonus,
                    evidence=f"frasa '{phrase}'" + (" (di title/meta)" if in_head else ""),
                    description=f"Terdeteksi istilah perjudian '{phrase}'",
                )
            )

    # 2. Transactional / operational promo phrases
    for phrase, weight in _TRANSACTIONAL_PHRASES:
        if _phrase_in_text(phrase, full_text):
            hits.append(
                SignalHit(
                    code=f"kw_tx:{phrase.replace(' ', '_')}",
                    category="transactional_ops",
                    weight=weight,
                    evidence=f"frasa '{phrase}'",
                    description=f"Terdeteksi indikator transaksi/promosi '{phrase}'",
                )
            )

    # 3. Domain / URL lexical signals (bobot sedang; nama domain saja tidak cukup).
    # Token harus cocok sebagai bagian label domain/segmen path utuh, bukan substring bebas:
    # "alphabet.com"/"betterhelp.com" tidak boleh dianggap token "bet" (audit P1 #10).
    host_url = f"{parsed.base_host or ''} {parsed.base_url}".lower()
    matched_dom_tokens = [tok for tok in _DOMAIN_TOKENS if _has_domain_token(tok, host_url)]
    if matched_dom_tokens:
        sample = ", ".join(matched_dom_tokens[:4])
        hits.append(
            SignalHit(
                code="domain_url_tokens",
                category="domain_url",
                weight=min(12.0, 5.0 * len(matched_dom_tokens)),
                evidence=f"token pada host/URL: {sample}",
                description=f"Host/URL mengandung token terkait perjudian ({sample})",
            )
        )

    # 4. Page structure signals
    op_form_matches: list[str] = []
    for form in parsed.forms:
        fields_low = {n.lower() for n in form.input_names}
        matched = sorted(f for f in fields_low if any(k in f for k in _OP_FORM_FIELDS))
        has_pw = "password" in form.input_types
        if len(matched) >= 2 or (has_pw and matched):
            op_form_matches.extend(matched)
    if op_form_matches:
        unique_fields = sorted(set(op_form_matches))[:6]
        bank_keys = ("bank", "rekening", "norek", "deposit", "nominal")
        has_bank = any(k in f for f in unique_fields for k in bank_keys)
        weight = 18.0 if has_bank else 10.0
        hits.append(
            SignalHit(
                code="structure_operator_form",
                category="page_structure",
                weight=weight,
                evidence=f"field form: {', '.join(unique_fields)}",
                description="Halaman memiliki form registrasi/login/transaksi kandidat operator",
            )
        )

    # Action CTA links (daftar/login/deposit/livechat/wa.me)
    matched_cta: set[str] = set()
    for lnk in parsed.links:
        combo = f"{lnk.text} {lnk.url}".lower()
        for hint in _OP_LINK_HINTS:
            if hint in combo:
                matched_cta.add(hint)
    if len(matched_cta) >= 3:
        sample = ", ".join(sorted(matched_cta)[:5])
        hits.append(
            SignalHit(
                code="structure_action_links",
                category="page_structure",
                weight=10.0,
                evidence=f"CTA link: {sample}",
                description=f"Struktur navigasi menampilkan beberapa tautan aksi ({sample})",
            )
        )

    # Cross-domain redirect / meta-refresh / JS redirect hint
    if redirects is not None and (
        redirects.crossed_registrable_domain
        or redirects.meta_refresh_url
        or redirects.js_redirect_urls
    ):
        parts: list[str] = []
        if redirects.crossed_registrable_domain:
            parts.append(f"lintas domain ({' -> '.join(redirects.domains_visited[:4])})")
        if redirects.meta_refresh_url:
            parts.append("meta-refresh")
        if redirects.js_redirect_urls:
            parts.append("JS redirect")
        hits.append(
            SignalHit(
                code="structure_redirect_chain",
                category="page_structure",
                weight=8.0,
                evidence=", ".join(parts),
                description="Terdapat pola redirect lintas domain / pengalihan halaman",
            )
        )

    # 5. Konten judol yang disembunyikan CSS (ciri injeksi SEO-hijack pada situs korban).
    # Sengaja kategori terpisah: bukti ini tidak terlihat di screenshot, jadi reviewer harus
    # tahu bahwa sinyalnya berasal dari teks tersembunyi.
    hidden_low = (parsed.hidden_text or "").lower()
    if hidden_low:
        hidden_hits = [
            phrase for phrase, _ in _CORE_GAMBLING_PHRASES if _phrase_in_text(phrase, hidden_low)
        ]
        if hidden_hits:
            sample = ", ".join(hidden_hits[:4])
            hits.append(
                SignalHit(
                    code="structure_hidden_injection",
                    category="page_structure",
                    weight=10.0,
                    evidence=f"teks judol disembunyikan CSS ({len(hidden_hits)} frasa: {sample})",
                    description=(
                        "Konten perjudian tersembunyi di DOM (tidak terlihat pengunjung) — "
                        "indikasi injeksi pihak ketiga / SEO-hijack"
                    ),
                )
            )

    return hits
