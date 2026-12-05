"""Muat keluaran capture ke parameter POST dossier (manual_payments / abuse_tickets)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_ITEM_TO_METHOD: dict[str, str] = {
    "PAY_BANK": "Bank",
    "PAY_EWALLET": "E-wallet",
    "PAY_QRIS": "QRIS",
    "PAY_VA": "VA",
}


def normalize_manual_payments_for_builder(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Samakan skema capture (item_code) ke {method, detail} yang dibaca dossier_builder."""
    out: list[dict[str, Any]] = []
    for raw in records:
        r = dict(raw)
        if r.get("method") and r.get("detail"):
            out.append(r)
            continue
        code = str(r.get("item_code") or "")
        method = _ITEM_TO_METHOD.get(code)
        detail = r.get("detail") or ""
        if code == "PAY_QRIS" and r.get("nmid"):
            detail = f"QRIS NMID {r['nmid']}"
        elif code == "PAY_BANK" and r.get("account_number"):
            bank = r.get("bank") or "BANK"
            name = r.get("account_name")
            detail = f"{bank} {r['account_number']}" + (f" a.n. {name}" if name else "")
        elif code == "PAY_VA" and r.get("va_number"):
            detail = f"VA {r['va_number']}"
        elif not detail and r.get("account_number"):
            detail = f"{r.get('bank') or r.get('ewallet') or 'PAY'} {r['account_number']}"
        if method and detail:
            r["method"] = method
            r["detail"] = str(detail)
            out.append(r)
    return out


def load_manual_payments(path: str | Path) -> list[dict[str, Any]]:
    """Baca payment_evidence.json atau manual_payments.json dari folder capture."""
    p = Path(path)
    if p.is_dir():
        for name in ("manual_payments.json", "payment_evidence.json"):
            candidate = p / name
            if candidate.is_file():
                p = candidate
                break
    raw = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and "manual_payments" in raw:
        return list(raw["manual_payments"])
    raise ValueError(f"format tidak dikenali: {p}")


def load_abuse_tickets(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if p.is_dir():
        p = p / "aduan_evidence.json"
    raw = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and "abuse_tickets" in raw:
        return list(raw["abuse_tickets"])
    raise ValueError(f"format tidak dikenali: {p}")
