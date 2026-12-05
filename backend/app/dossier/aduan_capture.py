"""Bantu ambil bukti ACT_ADUAN / ACT_TICKET (semi-otomatis, headed direkomendasikan)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from app.core.config import Settings, get_settings
from app.dossier.schemas import AbuseTicketRecord

WIB = ZoneInfo("Asia/Jakarta")
_ADUAN_URL = "https://aduankonten.id/"
_REF_PATTERNS = (
    re.compile(r"kode\s+laporan[:\s#-]*([A-Z0-9-]{6,32})", re.I),
    re.compile(r"nomor\s+(?:aduan|laporan|tiket)[:\s#-]*([A-Z0-9-]{6,32})", re.I),
    re.compile(r"\b(ADUAN-[A-Z0-9-]{4,24})\b", re.I),
)


@dataclass
class AduanCaptureResult:
    seed_domain: str
    tickets: list[AbuseTicketRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    output_dir: str = ""

    def to_api_payload(self) -> dict:
        return {
            "abuse_tickets": [t.to_api_dict() for t in self.tickets],
            "errors": self.errors,
        }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_ref(text: str) -> str | None:
    for pat in _REF_PATTERNS:
        m = pat.search(text or "")
        if m:
            return m.group(1).strip().upper()
    return None


def capture_aduan_evidence(
    seed_domain: str,
    *,
    contact_email: str,
    reporter_name: str = "Tim Hackathon 303",
    report_text: str | None = None,
    output_dir: str | Path | None = None,
    headed: bool = True,
    pause_after_open_seconds: float = 0.0,
    pause_before_screenshot_seconds: float = 45.0,
    item_code: str = "ACT_ADUAN",
    channel: str = "aduankonten",
    settings: Settings | None = None,
) -> AduanCaptureResult:
    """Buka aduankonten.id, isi field dasar, tunggu operator submit manual, simpan ref + screenshot.

    Form resmi sering berubah & punya CAPTCHA — skrip tidak mengirim otomatis.
    Setelah halaman sukses tampil, ref_id di-parse dari teks halaman.
    """
    st = settings or get_settings()
    host = seed_domain.strip().lower().removeprefix("www.")
    out = Path(output_dir or (Path(st.evidence_dir) / "aduan_capture" / host))
    out.mkdir(parents=True, exist_ok=True)
    result = AduanCaptureResult(seed_domain=host, output_dir=str(out))

    body = report_text or (
        f"Laporan situs judi daring ilegal: https://{host}/ — "
        "promosi slot/togel, deposit/withdraw, tanpa izin Kominfo."
    )

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=not headed)
            context = browser.new_context(viewport={"width": 1280, "height": 900})
            page = context.new_page()
            page.goto(_ADUAN_URL, wait_until="domcontentloaded", timeout=st.playwright_timeout_ms)
            if pause_after_open_seconds > 0:
                page.wait_for_timeout(int(pause_after_open_seconds * 1000))

            # Best-effort prefill (selector bisa berbeda tiap rilis UI)
            for val, selectors in (
                (reporter_name, ("input[name*=nama i]", "#nama", "input[placeholder*=Nama i]")),
                (contact_email, ("input[type=email]", "input[name*=email i]", "#email")),
                (f"https://{host}/", ("input[name*=url i]", "input[placeholder*=URL i]", "#url")),
            ):
                for sel in selectors:
                    try:
                        loc = page.locator(sel).first
                        if loc.is_visible(timeout=600):
                            loc.fill(val, timeout=2000)
                            break
                    except PlaywrightError:
                        continue

            for sel in ("textarea", "textarea[name*=isi i]", "#deskripsi"):
                try:
                    ta = page.locator(sel).first
                    if ta.is_visible(timeout=600):
                        ta.fill(body, timeout=4000)
                        break
                except PlaywrightError:
                    continue

            result.errors.append(
                "Lengkapi form & klik kirim manual di browser; "
                f"menunggu {pause_before_screenshot_seconds}s sebelum capture."
            )
            page.wait_for_timeout(int(pause_before_screenshot_seconds * 1000))

            text = page.inner_text("body")
            ref = _extract_ref(text)
            shot = out / f"aduan_{host}_{datetime.now(WIB).strftime('%Y%m%dT%H%M%S')}.png"
            page.screenshot(path=str(shot), full_page=True)
            sha = _sha256_file(shot)

            if ref:
                result.tickets.append(
                    AbuseTicketRecord(
                        item_code=item_code,  # type: ignore[arg-type]
                        channel=channel,
                        ref_id=ref,
                        page_url=page.url,
                        captured_at=datetime.now(WIB),
                        screenshot_path=str(shot),
                        screenshot_sha256=sha,
                    )
                )
            else:
                result.errors.append(
                    "ref_id tidak terdeteksi — isi manual ke abuse_tickets saat generate dossier"
                )

            context.close()
            browser.close()
    except PlaywrightError as e:
        result.errors.append(str(e))

    (out / "aduan_evidence.json").write_text(
        json.dumps(result.to_api_payload(), indent=2, default=str), encoding="utf-8"
    )
    return result
