"""Tahap 2 dossier: kumpulkan PAY_* (dan opsional ACT_*) otomatis untuk builder."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.dossier.payment_capture import PaymentCaptureResult, capture_payment_evidence
from app.dossier.team_identity import get_team_test_identity


def collect_manual_payments(
    seed_domain: str,
    *,
    settings: Settings | None = None,
    output_dir: str | Path | None = None,
    headed: bool | None = None,
    pause_on_register_seconds: float | None = None,
    skip_register: bool = False,
) -> PaymentCaptureResult:
    """Daftar/login akun tim → halaman deposit → manual_payments untuk dossier."""
    st = settings or get_settings()
    ident = get_team_test_identity(st)
    eff_headed = st.dossier_payment_headed if headed is None else headed
    eff_pause = (
        st.dossier_payment_pause_seconds
        if pause_on_register_seconds is None
        else pause_on_register_seconds
    )
    out = output_dir or Path(st.evidence_dir) / "payment_capture" / seed_domain.strip().lower()
    return capture_payment_evidence(
        seed_domain,
        output_dir=out,
        identity=ident,
        skip_register=skip_register,
        headed=eff_headed,
        pause_on_register_seconds=eff_pause,
        settings=st,
        prefer_login=True,
    )


def manual_payments_as_dicts(result: PaymentCaptureResult) -> list[dict[str, Any]]:
    return [p.to_api_dict() for p in result.manual_payments]


def merge_manual_evidence_into_body(
    body: dict[str, Any],
    seed_domain: str,
    *,
    settings: Settings | None = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Dipanggil dossier_collector sebelum render: isi manual_payments jika belum ada.

    Parameter body sama seperti POST /api/candidates/{cid}/dossier. Tidak menimpa
    manual_payments / abuse_tickets yang sudah dikirim tim kecuali force_refresh=True.
    """
    st = settings or get_settings()
    out = dict(body)

    if force_refresh or not out.get("manual_payments"):
        if st.dossier_auto_collect_payments:
            pay_res = collect_manual_payments(seed_domain, settings=st)
            out["manual_payments"] = manual_payments_as_dicts(pay_res)
            out.setdefault("_manual_evidence_meta", {})
            out["_manual_evidence_meta"]["payment"] = {
                "logged_in": pay_res.logged_in,
                "registered": pay_res.registered,
                "errors": pay_res.errors,
                "output_dir": pay_res.output_dir,
            }

    if not out.get("abuse_tickets") and st.dossier_auto_collect_aduan:
        from app.dossier.aduan_capture import capture_aduan_evidence

        contact = st.hackathon_team_contact_email.strip()
        if not contact:
            out.setdefault("_manual_evidence_meta", {})
            out["_manual_evidence_meta"]["aduan"] = {
                "skipped": "HACKATHON_TEAM_CONTACT_EMAIL kosong"
            }
        else:
            aduan = capture_aduan_evidence(
                seed_domain,
                contact_email=contact,
                headed=st.dossier_aduan_headed,
                pause_before_screenshot_seconds=st.dossier_aduan_wait_seconds,
                settings=st,
            )
            out["abuse_tickets"] = [t.to_api_dict() for t in aduan.tickets]

    return out
