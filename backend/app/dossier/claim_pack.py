"""Kompres daftar klaim ke cap poin/klaster tanpa mengarang bukti baru."""

from __future__ import annotations

from app.submission.dossier_items import ITEM_POINTS


def _points(item_code: str) -> int:
    return ITEM_POINTS.get(item_code, (0, "", ""))[0]


def pack_claims_to_cap(
    claims: list[dict],
    *,
    cap: int = 20,
    drop_priority: tuple[str, ...] = (),
) -> tuple[list[dict], int, int]:
    """Buang klaim opsional sampai total <= cap. EVID_* tidak pernah dibuang.

    Returns: (claims_final, raw_points, capped_points)
    """
    if not claims:
        return [], 0, 0
    working = list(claims)
    raw = sum(_points(c["item_code"]) for c in working)
    if raw <= cap:
        return _canonical_order(working), raw, raw

    drop_rank = {code: i for i, code in enumerate(drop_priority)}
    default_rank = len(drop_priority) + 100

    optional = [c for c in working if not c["item_code"].startswith("EVID_")]
    mandatory = [c for c in working if c["item_code"].startswith("EVID_")]

    # drop_priority: index 0 = paling dulu dibuang, index besar = paling dilindungi.
    # Urutkan naik (paling dulu dibuang di depan), lalu pop(0) sampai total <= cap.
    optional_sorted = sorted(
        optional,
        key=lambda c: (drop_rank.get(c["item_code"], default_rank), -_points(c["item_code"])),
    )

    kept_optional: list[dict] = list(optional_sorted)
    while kept_optional:
        total = sum(_points(c["item_code"]) for c in mandatory + kept_optional)
        if total <= cap:
            break
        kept_optional.pop(0)

    final = mandatory + kept_optional
    raw_final = sum(_points(c["item_code"]) for c in final)
    return _canonical_order(final), raw_final, min(cap, raw_final)


_CANONICAL_ORDER: tuple[str, ...] = (
    "EVID_BASIC",
    "EVID_ACTIVE",
    "EVID_KEYWORD",
    "EVID_FINGERPRINT",
    "LINK_ALT",
    "KLASTER_SIG1",
    "KLASTER_SIG2",
    "KLASTER_3",
    "KLASTER_10",
    "KLASTER_DOSSIER",
    "PAY_BANK",
    "PAY_EWALLET",
    "PAY_QRIS",
    "PAY_VA",
    "PAY_MAP",
    "ADS_NETWORK",
    "ADS_AUDIT",
    "ADS_STORE",
    "ADS_REDIRECT",
    "LEGAL_CLAIM",
    "LEGAL_INCONSISTENT",
    "ACT_TICKET",
    "ACT_ADUAN",
    "ACT_ACK",
    "ACT_AD",
    "ACT_NXDOMAIN",
    "ACT_BLOCK",
    "ACT_MULTIRAIL",
    "ACT_FULL",
)


def _canonical_order(claims: list[dict]) -> list[dict]:
    """Susun klaim mengikuti urutan section PDF (stabil, tidak mengubah isi)."""
    rank = {code: i for i, code in enumerate(_CANONICAL_ORDER)}
    return sorted(claims, key=lambda c: rank.get(c["item_code"], len(_CANONICAL_ORDER)))


def claimed_codes(claims: list[dict]) -> set[str]:
    return {c["item_code"] for c in claims}


def reassign_evidence_pages(claims: list[dict], *, offset: int = 0, klaster_pages: int = 1) -> list[dict]:
    """Set ulang evidence_page setelah pack agar selaras dengan urutan section PDF.

    ``offset`` menggeser semua halaman section karena sampul atau blok claims.json
    bisa memakan lebih dari satu halaman.
    """
    codes = claimed_codes(claims)
    section_page: dict[str, int] = {
        "EVID_BASIC": 3 + offset,
        "EVID_ACTIVE": 3 + offset,
        "EVID_KEYWORD": 4 + offset,
        "EVID_FINGERPRINT": 4 + offset,
    }
    page = 5 + offset
    if "LINK_ALT" in codes:
        section_page["LINK_ALT"] = page
        page += 1
    if any(c.startswith("KLASTER") for c in codes):
        klaster_page = page
        for c in codes:
            if c.startswith("KLASTER"):
                section_page[c] = klaster_page
        page += max(1, klaster_pages)
    if any(c.startswith("PAY_") for c in codes):
        pay_page = page
        for c in codes:
            if c.startswith("PAY_"):
                section_page[c] = pay_page
        page += 1
    if "ADS_REDIRECT" in codes:
        section_page["ADS_REDIRECT"] = page
        page += 1
    if any(
        c in codes
        for c in (
            "ADS_NETWORK",
            "ADS_AUDIT",
            "ADS_STORE",
            "LEGAL_CLAIM",
            "LEGAL_INCONSISTENT",
        )
    ):
        ads_page = page
        for c in (
            "ADS_NETWORK",
            "ADS_AUDIT",
            "ADS_STORE",
            "LEGAL_CLAIM",
            "LEGAL_INCONSISTENT",
        ):
            if c in codes:
                section_page[c] = ads_page
        page += 1
    if any(c.startswith("ACT_") for c in codes):
        act_page = page
        for c in codes:
            if c.startswith("ACT_"):
                section_page[c] = act_page
    out: list[dict] = []
    for c in claims:
        nc = dict(c)
        nc["evidence_page"] = section_page.get(c["item_code"], c.get("evidence_page", 3))
        out.append(nc)
    return out

