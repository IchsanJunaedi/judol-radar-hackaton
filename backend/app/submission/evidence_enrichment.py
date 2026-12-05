"""Enrichment bukti tambahan: PAY_MAP, ADS_STORE, LEGAL_INCONSISTENT, gate kualitas PAY."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.submission.dossier_collector import DossierEvidence

_NMID = re.compile(r"\b(ID\d{12,18})\b", re.I)
_DIGITS8 = re.compile(r"\d{8,20}")
_MIN_DEPOSIT = re.compile(
    r"(min(?:imal)?\s*(?:deposit|depo)|deposit\s*min(?:imal)?)[^0-9]{0,30}(rp\.?\s*)?([\d][\d.,]{3,12})",
    re.I,
)
_HOURS = re.compile(r"(24\s*jam|24\/7|jam\s*operasi[^.]{0,40})", re.I)
_PG_HINT = re.compile(r"(payment\s*gateway|pg\s*|va\s*prefix|virtual\s*account)", re.I)

_LICENSE_NUM = re.compile(
    r"(lisensi|license|no\.?\s*ref|registration)[^A-Za-z0-9]{0,12}([A-Z0-9][\w/-]{4,24})",
    re.I,
)

_PLAY_STORE = re.compile(
    r"https?://play\.google\.com/store/apps/details\?[^\"'\s]+",
    re.I,
)
_APK_LINK = re.compile(r"https?://[^\"'\s]+\.apk(?:\?[^\"'\s]*)?", re.I)
_PKG = re.compile(r"\b(com\.[a-z][a-z0-9_]{1,}(?:\.[a-z0-9_]+)+)\b", re.I)


_REGULATOR_LABELS = ("PAGCOR", "Malta Gaming Authority (MGA)", "UK Gambling Commission", "Curacao eGaming")


def payment_detail_sufficient(method: str, detail: str) -> bool:
    """Jangan klaim PAY jika detail terlalu samar (alur panitia menolak 'QRIS' saja)."""
    m = (method or "").strip()
    d = (detail or "").strip()
    if not m or not d:
        return False
    if m.lower() == "qris":
        if _NMID.search(d):
            return True
        if _DIGITS8.search(d) and len(d) > 12:
            return True
        return False
    if m.lower() in ("bank", "va", "e-wallet"):
        return bool(_DIGITS8.search(d))
    return len(d) >= 8


def filter_payment_findings(items: list[dict]) -> list[dict]:
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for pf in items:
        method = str(pf.get("method", ""))
        detail = str(pf.get("detail", ""))
        if not payment_detail_sufficient(method, detail):
            continue
        key = (method, detail[:120])
        if key in seen:
            continue
        seen.add(key)
        out.append({"method": method, "detail": detail})
    return out


def extract_store_listings(html: str) -> list[dict]:
    listings: list[dict] = []
    seen: set[str] = set()
    for m in _PLAY_STORE.finditer(html):
        url = m.group(0).rstrip("\"')")
        if url not in seen:
            seen.add(url)
            listings.append({"kind": "play_store", "label": "Google Play", "url": url})
    for m in _APK_LINK.finditer(html):
        url = m.group(0).rstrip("\"')")
        if url not in seen:
            seen.add(url)
            listings.append({"kind": "apk", "label": "APK unduhan", "url": url})
    for m in _PKG.finditer(html):
        pkg = m.group(1)
        if pkg.count(".") >= 2 and pkg not in seen:
            seen.add(pkg)
            listings.append({"kind": "package", "label": pkg, "url": f"package:{pkg}"})
        if len(listings) >= 8:
            break
    return listings[:8]


def analyze_legal_inconsistencies(html: str, existing_claims: list[dict]) -> list[dict]:
    """Klaim regulator tanpa nomor lisensi yang dapat dibaca di HTML."""
    out: list[dict] = []
    for claim in existing_claims:
        label = str(claim.get("label", ""))
        if not any(reg in label for reg in _REGULATOR_LABELS):
            continue
        pat = None
        if "PAGCOR" in label:
            pat = r"pagcor"
        elif "MGA" in label:
            pat = r"mga|malta gaming"
        elif "UK" in label:
            pat = r"gamblingcommission|ukgc"
        elif "Curacao" in label:
            pat = r"curacao"
        if not pat:
            continue
        m = re.search(pat, html, re.I)
        if not m:
            continue
        window = html[max(0, m.start() - 80) : m.start() + 220]
        if _LICENSE_NUM.search(window):
            continue
        out.append(
            {
                "label": label,
                "note": (
                    "Teks klaim regulator tercantum tanpa nomor lisensi/registration "
                    "yang dapat dicocokkan di cuplikan HTML mentah."
                ),
            }
        )
    return out


_BANK_TOKENS = {
    "bca": "BCA",
    "bri": "BRI",
    "bni": "BNI",
    "mandiri": "Mandiri",
    "cimb": "CIMB Niaga",
    "permata": "Permata",
    "danamon": "Danamon",
    "btn": "BTN",
    "bsi": "BSI",
    "jenius": "Jenius",
    "seabank": "SeaBank",
    "ocbc": "OCBC",
    "panin": "Panin",
    "bjb": "BJB",
    "mega": "Bank Mega",
    "bca digital": "BCA Digital",
}
_EWALLET_TOKENS = {
    "dana": "DANA",
    "ovo": "OVO",
    "gopay": "GoPay",
    "shopeepay": "ShopeePay",
    "shopee pay": "ShopeePay",
    "linkaja": "LinkAja",
    "link aja": "LinkAja",
    "voucher88": "Voucher88",
    "qris": "QRIS",
    "q-ris": "QRIS",
    "sakuku": "Sakuku",
}
_SCHEDULE_RE = re.compile(
    r"(?:senin|selasa|rabu|kamis|jumat|sabtu|minggu|setiap\s*hari)\s*[-–:][^|.]{0,60}?"
    r"(?:wib|offline|tidak\s*ada)",
    re.I,
)


def build_static_payment_map(text: str, source_url: str) -> dict | None:
    """Peta pembayaran dari halaman statis situs (jadwal bank / cara deposit).

    Hanya dipakai bila ada bukti nyata di halaman: daftar instrumen, jam operasi,
    minimum deposit, atau petunjuk payment gateway. Nomor rekening/NMID tidak
    pernah dikarang di sini.
    """
    raw = re.sub(r"\s+", " ", text or "")
    low = raw.lower()
    banks = sorted({label for token, label in _BANK_TOKENS.items() if re.search(rf"\b{re.escape(token)}\b", low)})
    wallets = sorted({label for token, label in _EWALLET_TOKENS.items() if token in low})
    schedule = [m.group(0).strip() for m in _SCHEDULE_RE.finditer(raw)][:12]
    hours = "24 jam" if re.search(r"24\s*jam|24\/7", low) else ""
    if schedule and not hours:
        hours = "; ".join(schedule[:3])
    min_m = _MIN_DEPOSIT.search(raw)
    min_deposit = f"Rp {min_m.group(3)}" if min_m and min_m.lastindex and min_m.lastindex >= 3 else ""
    pg_hint = "Ya" if _PG_HINT.search(raw) else ""
    instruments = banks + [w for w in wallets if w != "QRIS"]
    qris = "QRIS" in wallets or "qris" in low

    score = (
        (1 if len(instruments) >= 3 else 0)
        + (1 if (schedule or hours) else 0)
        + (1 if min_deposit else 0)
        + (1 if (pg_hint or qris) else 0)
    )
    if score < 2:
        return None

    return {
        "methods": ["Static page"],
        "instruments": "; ".join(instruments[:10]) + ("; QRIS" if qris else ""),
        "banks": banks,
        "wallets": wallets,
        "qris": qris,
        "min_deposit": min_deposit,
        "hours": hours,
        "schedule": schedule,
        "pg_hint": pg_hint,
        "score": score,
        "source_url": source_url,
        "excerpt": raw[:700],
    }


def build_payment_map(findings: list[dict], deposit_excerpt: str) -> dict | None:
    if len(findings) < 2 and len(deposit_excerpt) < 120:
        return None
    methods = sorted({str(f.get("method")) for f in findings if f.get("method")})
    text = deposit_excerpt or " ".join(f"{f['method']} {f['detail']}" for f in findings)
    min_m = _MIN_DEPOSIT.search(text)
    amount = min_m.group(3) if min_m and min_m.lastindex and min_m.lastindex >= 3 else ""
    min_deposit = f"Rp {amount}" if amount else ""
    hours_m = _HOURS.search(text)
    hours = hours_m.group(0) if hours_m else ""
    pg = "Ya" if _PG_HINT.search(text) or any(f.get("method") == "VA" for f in findings) else ""
    instruments = "; ".join(f"{f['method']}: {f['detail']}" for f in findings[:8])
    if len(methods) < 2 and not min_deposit:
        return None
    return {
        "methods": methods,
        "instruments": instruments,
        "min_deposit": min_deposit,
        "hours": hours,
        "pg_hint": pg,
        "excerpt": (deposit_excerpt or instruments)[:800],
    }


def enrich_dossier_evidence(ev: "DossierEvidence", homepage_html: str = "") -> None:
    html = homepage_html or ""
    ev.payment_findings = filter_payment_findings(ev.payment_findings)
    ev.store_listings = extract_store_listings(html)
    ev.legal_inconsistencies = analyze_legal_inconsistencies(html, ev.legal_claims)
    ev.payment_map = build_payment_map(ev.payment_findings, ev.deposit_text_excerpt)
