"""Skema keluaran untuk manual_payments & abuse_tickets (POST dossier API)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

PaymentItemCode = Literal["PAY_BANK", "PAY_EWALLET", "PAY_QRIS", "PAY_VA"]
AbuseItemCode = Literal["ACT_ADUAN", "ACT_TICKET", "ACT_MULTIRAIL"]


class ManualPaymentRecord(BaseModel):
    """Satu instrumen pembayaran + screenshot untuk dossier_builder."""

    item_code: PaymentItemCode
    instrument: str = Field(..., description="Label singkat: BCA, QRIS, VA BNI, DANA, dll.")
    detail: str = Field(..., description="Teks bukti terpampang (rekening, NMID, nomor VA, dll.)")
    bank: str | None = None
    account_number: str | None = None
    account_name: str | None = None
    ewallet: str | None = None
    nmid: str | None = None
    va_prefix: str | None = None
    va_number: str | None = None
    page_url: str
    captured_at: datetime
    screenshot_path: str
    screenshot_sha256: str
    notes: str | None = None

    def to_api_dict(self) -> dict[str, Any]:
        """Dict untuk body manual_payments saat generate dossier."""
        return self.model_dump(mode="json")


class AbuseTicketRecord(BaseModel):
    """Tiket aduan/abuse + screenshot halaman sukses."""

    item_code: AbuseItemCode
    channel: str = Field(..., description="aduankonten, cloudflare, registrar, dll.")
    ref_id: str
    page_url: str
    captured_at: datetime
    screenshot_path: str
    screenshot_sha256: str
    status: str = "submitted"
    notes: str | None = None

    def to_api_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")
