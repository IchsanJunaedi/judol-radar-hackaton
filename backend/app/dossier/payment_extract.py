"""Ekstraksi instrumen PAY_* dari teks halaman deposit (regex/heuristik Indonesia)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_ID_BANKS = (
    "BCA",
    "BRI",
    "BNI",
    "MANDIRI",
    "CIMB",
    "PERMATA",
    "DANAMON",
    "BTN",
    "BSI",
    "JENIUS",
    "SEABANK",
)
_EWALLETS = ("DANA", "OVO", "GOPAY", "GO PAY", "LINKAJA", "SHOPEEPAY", "SAKUKU")

_RE_ACCOUNT = re.compile(
    r"(?:(" + "|".join(_ID_BANKS) + r")\b)[^0-9]{0,40}([0-9]{8,16})",
    re.IGNORECASE,
)
_RE_ACCOUNT_REVERSE = re.compile(
    r"([0-9]{8,16})[^0-9]{0,40}(?:a\.?n\.?|atas\s+nama|nama)[:\s]+([A-Za-z0-9 .,'-]{3,60})",
    re.IGNORECASE,
)
_RE_NMID = re.compile(r"\bNMID[:\s]*([0-9]{10,20})\b", re.IGNORECASE)
_RE_NMID_ID = re.compile(r"\b(ID\d{12,18})\b", re.IGNORECASE)
_RE_QRIS = re.compile(r"\bQRIS\b", re.IGNORECASE)
_RE_VA = re.compile(
    r"\b(?:VA|virtual\s+account|norek\s+va)[:\s]*([0-9]{8,20})\b",
    re.IGNORECASE,
)
_RE_VA_PREFIX_HINT = re.compile(r"\b(88[0-9]{3,6}|89[0-9]{3,6})\b")
_RE_EWALLET = re.compile(
    r"\b(" + "|".join(_EWALLETS) + r")\b[^0-9]{0,20}([0-9+][0-9\s-]{7,18})",
    re.IGNORECASE,
)


@dataclass
class ExtractedPayment:
    item_code: str
    instrument: str
    detail: str
    bank: str | None = None
    account_number: str | None = None
    account_name: str | None = None
    ewallet: str | None = None
    nmid: str | None = None
    va_prefix: str | None = None
    va_number: str | None = None


@dataclass
class PaymentExtractionResult:
    items: list[ExtractedPayment] = field(default_factory=list)
    raw_snippet: str = ""


def _dedupe_key(p: ExtractedPayment) -> tuple[str, str, str]:
    return (p.item_code, p.instrument.upper(), p.detail[:80])


def extract_payments_from_text(text: str, *, max_snippet: int = 12_000) -> PaymentExtractionResult:
    """Parse teks visible halaman deposit; kembalikan 0..N instrumen."""
    compact = re.sub(r"[ \t]+", " ", text or "")
    compact = re.sub(r"\n{3,}", "\n\n", compact).strip()
    snippet = compact[:max_snippet]
    found: list[ExtractedPayment] = []
    seen: set[tuple[str, str, str]] = set()

    def _add(p: ExtractedPayment) -> None:
        k = _dedupe_key(p)
        if k in seen:
            return
        seen.add(k)
        found.append(p)

    for m in _RE_ACCOUNT.finditer(compact):
        bank = m.group(1).upper()
        acct = m.group(2)
        name = ""
        tail = compact[m.end() : m.end() + 120]
        nm = re.search(r"(?:a\.?n\.?|atas\s+nama)[:\s]+([A-Za-z0-9 .,'-]{3,60})", tail, re.I)
        if nm:
            name = nm.group(1).strip()
        detail = f"{bank} {acct}" + (f" a.n. {name}" if name else "")
        _add(
            ExtractedPayment(
                item_code="PAY_BANK",
                instrument=bank,
                detail=detail,
                bank=bank,
                account_number=acct,
                account_name=name or None,
            )
        )

    for m in _RE_ACCOUNT_REVERSE.finditer(compact):
        acct, name = m.group(1), m.group(2).strip()
        window = compact[max(0, m.start() - 80) : m.start()]
        bank_m = re.search(r"\b(" + "|".join(_ID_BANKS) + r")\b", window, re.I)
        bank = bank_m.group(1).upper() if bank_m else "BANK"
        detail = f"{bank} {acct} a.n. {name}"
        _add(
            ExtractedPayment(
                item_code="PAY_BANK",
                instrument=bank,
                detail=detail,
                bank=bank,
                account_number=acct,
                account_name=name,
            )
        )

    nmid_m = _RE_NMID_ID.search(compact) or _RE_NMID.search(compact)
    if nmid_m:
        nmid = nmid_m.group(1)
        detail = f"QRIS NMID {nmid}" if not nmid.upper().startswith("ID") else f"QRIS {nmid}"
        _add(
            ExtractedPayment(
                item_code="PAY_QRIS",
                instrument="QRIS",
                detail=detail,
                nmid=nmid,
            )
        )

    for m in _RE_VA.finditer(compact):
        va_num = m.group(1)
        prefix_m = _RE_VA_PREFIX_HINT.search(va_num[:5])
        prefix = prefix_m.group(1) if prefix_m else va_num[:5]
        _add(
            ExtractedPayment(
                item_code="PAY_VA",
                instrument=f"VA {prefix}",
                detail=f"VA {va_num}",
                va_prefix=prefix,
                va_number=va_num,
            )
        )

    for m in _RE_EWALLET.finditer(compact):
        wallet = re.sub(r"\s+", "", m.group(1).upper())
        if wallet == "GOPAY":
            wallet = "GOPAY"
        num = re.sub(r"\s+", "", m.group(2))
        _add(
            ExtractedPayment(
                item_code="PAY_EWALLET",
                instrument=wallet,
                detail=f"{wallet} {num}",
                ewallet=wallet,
                account_number=num,
            )
        )

    return PaymentExtractionResult(items=found, raw_snippet=snippet)
