"""Daftar akun uji + screenshot halaman deposit untuk bukti PAY_* (semi-manual)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import BrowserContext, Page, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from app.core.config import Settings, get_settings
from app.crawler.playwright_engine import _dismiss_popup_overlays
from app.dossier.payment_extract import extract_payments_from_text
from app.dossier.schemas import ManualPaymentRecord
from app.dossier.team_identity import DummyIdentity, get_team_test_identity

WIB = ZoneInfo("Asia/Jakarta")
_SAFE = re.compile(r"[^a-zA-Z0-9._-]+")

DEFAULT_DEPOSIT_PATHS = (
    "/desktop/deposit",
    "/desktop/deposit/BANK",
    "/desktop/deposit/QRIS",
    "/desktop/deposit/EWALLET",
    "/desktop/deposit/VIRTUAL_ACCOUNT",
    "/mobile/deposit",
    "/m/deposit",
    "/deposit",
    "/Deposit",
    "/cashier",
    "/banking/deposit",
    "/account/deposit",
    "/member/deposit",
    "/wallet/deposit",
    "/transaction/deposit",
)

SITE_PROFILES: dict[str, dict[str, Any]] = {
    "dragon222": {
        "register_triggers": ["text=Daftar", "button:has-text(\"Daftar\")"],
        "login_triggers": ["text=Masuk", "button:has-text(\"Masuk\")"],
        "deposit_paths": list(DEFAULT_DEPOSIT_PATHS),
        "post_register_wait_ms": 4000,
    },
    "generic": {
        "register_triggers": [
            "text=Daftar",
            "text=DAFTAR",
            "text=Register",
            "a:has-text(\"Daftar\")",
        ],
        "login_triggers": ["text=Masuk", "text=Login", "text=LOGIN"],
        "deposit_paths": list(DEFAULT_DEPOSIT_PATHS),
        "post_register_wait_ms": 3000,
    },
}


@dataclass
class PaymentCaptureResult:
    seed_domain: str
    base_url: str
    identity: DummyIdentity | None
    registered: bool
    logged_in: bool
    manual_payments: list[ManualPaymentRecord] = field(default_factory=list)
    deposit_urls: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    output_dir: str = ""

    def to_api_payload(self) -> dict[str, Any]:
        return {
            "manual_payments": [p.to_api_dict() for p in self.manual_payments],
            "identity": (
                {
                    "username": self.identity.username,
                    "email": self.identity.email,
                    "phone": self.identity.phone,
                }
                if self.identity
                else None
            ),
            "deposit_urls": self.deposit_urls,
            "registered": self.registered,
            "logged_in": self.logged_in,
            "errors": self.errors,
        }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _now_wib() -> datetime:
    return datetime.now(WIB)


def _shot_path(out_dir: Path, host: str, label: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_host = _SAFE.sub("_", host).strip("_")[:60] or "host"
    safe_label = _SAFE.sub("_", label).strip("_")[:40] or "page"
    ts = _now_wib().strftime("%Y%m%dT%H%M%S")
    return out_dir / f"{safe_host}_{safe_label}_{ts}.png"


def _click_first_visible(page: Page, selectors: list[str], *, timeout_ms: int = 2500) -> bool:
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.is_visible(timeout=timeout_ms):
                loc.click(timeout=timeout_ms)
                return True
        except (PlaywrightError, PlaywrightTimeoutError):
            continue
    return False


def _fill_register_form(page: Page, ident: DummyIdentity) -> None:
    """Isi field registrasi umum operator judi ID (best-effort, tanpa ubah DOM)."""
    for text, pattern in (
        (ident.username, re.compile(r"user|login|nama.?pengguna|account", re.I)),
        (ident.phone, re.compile(r"hp|telepon|phone|wa|whatsapp|mobile", re.I)),
        (ident.email, re.compile(r"email|e-mail", re.I)),
        (ident.full_name, re.compile(r"nama.?lengkap|full.?name", re.I)),
    ):
        try:
            loc = page.get_by_placeholder(pattern)
            if loc.count() > 0:
                loc.first.fill(text, timeout=1500)
        except PlaywrightError:
            pass
    text_like = [
        (r"user(name)?|login|nickname|pengguna", ident.username),
        (r"email|e-?mail", ident.email),
        (r"(no\.?\s*)?hp|telepon|phone|whatsapp|wa", ident.phone),
        (r"nama\s+lengkap|full\s*name|nama", ident.full_name),
    ]
    try:
        candidates = page.locator(
            "input:visible:not([type=password]):not([type=hidden]):not([type=checkbox])"
        )
        count = candidates.count()
        for pattern, value in text_like:
            for i in range(min(count, 12)):
                el = candidates.nth(i)
                meta = " ".join(
                    filter(
                        None,
                        [
                            (el.get_attribute("name") or "").lower(),
                            (el.get_attribute("id") or "").lower(),
                            (el.get_attribute("placeholder") or "").lower(),
                        ],
                    )
                )
                if re.search(pattern, meta, re.I):
                    el.fill(value, timeout=2000)
                    break
    except PlaywrightError:
        pass

    pw = page.locator("input[type=password]:visible")
    try:
        n = pw.count()
        for i in range(n):
            pw.nth(i).fill(ident.password, timeout=2000)
    except PlaywrightError:
        pass

    for sel in (
        "input[type=checkbox]:visible",
        "label:has-text(\"18\") input",
        "label:has-text(\"Syarat\") input",
    ):
        try:
            box = page.locator(sel).first
            if box.is_visible(timeout=500) and not box.is_checked():
                box.check(timeout=800)
                break
        except PlaywrightError:
            continue


def _submit_register(page: Page) -> None:
    for sel in (
        "button:has-text(\"DAFTAR\")",
        "button:has-text(\"Daftar\")",
        "button:has-text(\"Register\")",
        "input[type=submit][value*=\"Daftar\" i]",
    ):
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=800):
                btn.click(timeout=3000)
                return
        except PlaywrightError:
            continue


def _maybe_logged_in(page: Page) -> bool:
    hints = (
        "text=Deposit",
        "text=DEPOSIT",
        "text=Withdraw",
        "text=Saldo",
        "text=Logout",
        "text=Keluar",
    )
    for h in hints:
        try:
            if page.locator(h).first.is_visible(timeout=1200):
                return True
        except PlaywrightError:
            continue
    return "/deposit" in page.url.lower() and page.url.rstrip("/") not in ("", "/")


def _login_if_requested(
    page: Page,
    profile: dict[str, Any],
    *,
    username: str,
    password: str,
) -> bool:
    _click_first_visible(page, profile.get("login_triggers", []))
    try:
        user_field = page.locator(
            "input:visible[type=text], input:visible[type=email], input:visible[name*=user i]"
        ).first
        user_field.fill(username, timeout=3000)
        page.locator("input:visible[type=password]").first.fill(password, timeout=3000)
    except PlaywrightError:
        return False
    for sel in ("button:has-text(\"Masuk\")", "button:has-text(\"Login\")", "button[type=submit]"):
        try:
            b = page.locator(sel).first
            if b.is_visible(timeout=800):
                b.click(timeout=4000)
                page.wait_for_timeout(2000)
                return _maybe_logged_in(page)
        except PlaywrightError:
            continue
    return False


_PAY_HINT = re.compile(
    r"(bank\s*(?:bca|bri|bni|mandiri|cimb|permata|danamon|btn|bsi|jenius|seabank)"
    r"|qris|virtual\s*account|\bnmid\b|\bdana\b|\bovo\b|\bgopay\b|\bshopeepay\b"
    r"|\blinkaja\b|\bsakuku\b|\brekening\b|\bno\.?\s*rek)",
    re.IGNORECASE,
)

_PAYMENT_TABS = ("Bank", "QRIS", "VA", "E-Wallet", "Ewallet", "Transfer", "Virtual Account")
_DEPOSIT_TRIGGERS = (
    "text=Deposit",
    "text=DEPOSIT",
    "text=Isi Saldo",
    "text=ISI SALDO",
    "text=Tambah Saldo",
    "text=Top Up",
    "text=Topup",
    "text=TOP UP",
    "a:has-text(\"Deposit\")",
    "button:has-text(\"Deposit\")",
)
_NEXT_STEP_TRIGGERS = (
    "text=Lanjut",
    "text=LANJUT",
    "text=Selanjutnya",
    "text=Konfirmasi",
    "text=Lanjutkan",
    "button:has-text(\"Lanjut\")",
)


def _collect_page_text(page: Page) -> str:
    """Gabungkan teks dokumen utama + semua iframe (banyak modal deposit pakai iframe)."""
    chunks: list[str] = []
    for frame in page.frames:
        try:
            txt = frame.inner_text("body", timeout=2000)
        except (PlaywrightError, PlaywrightTimeoutError):
            continue
        if txt:
            chunks.append(txt)
    if not chunks:
        try:
            chunks.append(page.inner_text("body"))
        except PlaywrightError:
            pass
    return "\n".join(chunks)


def _click_payment_tabs(page: Page) -> None:
    for tab in _PAYMENT_TABS:
        try:
            t = page.get_by_role("button", name=re.compile(tab, re.I)).first
            if t.is_visible(timeout=300):
                t.click(timeout=1200)
                page.wait_for_timeout(500)
                continue
        except (PlaywrightError, PlaywrightTimeoutError):
            pass
        try:
            t2 = page.locator(f"text={tab}").first
            if t2.is_visible(timeout=300):
                t2.click(timeout=1200)
                page.wait_for_timeout(500)
        except (PlaywrightError, PlaywrightTimeoutError):
            continue


def _parse_current_page(
    page: Page,
    *,
    out_dir: Path,
    host: str,
) -> tuple[str, list[ManualPaymentRecord], str | None]:
    """Parse kondisi halaman saat ini TANPA navigasi ulang (modal deposit tetap terbuka)."""
    _dismiss_popup_overlays(page)
    body_text = _collect_page_text(page)
    if not _PAY_HINT.search(body_text):
        _click_payment_tabs(page)
        body_text = _collect_page_text(page)
    extracted = extract_payments_from_text(body_text)
    shot = _shot_path(out_dir, host, "deposit")
    try:
        page.screenshot(path=str(shot), full_page=True)
    except (PlaywrightError, PlaywrightTimeoutError):
        try:
            page.screenshot(path=str(shot), full_page=False)
        except (PlaywrightError, PlaywrightTimeoutError):
            shot = Path()
    sha = _sha256_file(shot) if shot.exists() else ""
    captured = _now_wib()
    records: list[ManualPaymentRecord] = []
    seen_codes: set[str] = set()
    for item in extracted.items:
        if item.item_code in seen_codes:
            continue
        seen_codes.add(item.item_code)
        records.append(
            ManualPaymentRecord(
                item_code=item.item_code,  # type: ignore[arg-type]
                instrument=item.instrument,
                detail=item.detail,
                bank=item.bank,
                account_number=item.account_number,
                account_name=item.account_name,
                ewallet=item.ewallet,
                nmid=item.nmid,
                va_prefix=item.va_prefix,
                va_number=item.va_number,
                page_url=page.url,
                captured_at=captured,
                screenshot_path=str(shot) if str(shot) else "",
                screenshot_sha256=sha,
            )
        )
    err = None if records else "tidak ada instrumen PAY terdeteksi di teks halaman"
    return page.url, records, err


def _capture_deposit_page(
    page: Page,
    url: str,
    *,
    out_dir: Path,
    host: str,
    settings: Settings,
    timeout_ms: int,
) -> tuple[str, list[ManualPaymentRecord], str | None]:
    page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    page.wait_for_timeout(1500)
    return _parse_current_page(page, out_dir=out_dir, host=host)


def _try_deposit_nav(
    context: BrowserContext,
    page: Page,
    *,
    out_dir: Path,
    host: str,
    timeout_ms: int,
) -> tuple[str, list[ManualPaymentRecord], str | None]:
    """Klik menu Deposit/Isi Saldo pada SPA, lalu parse modal/tab baru tanpa reload."""
    last_err: str | None = "tidak ada menu deposit ditemukan"
    known_pages = {id(p) for p in context.pages}
    for sel in _DEPOSIT_TRIGGERS:
        try:
            loc = page.locator(sel).first
            if not loc.is_visible(timeout=600):
                continue
            loc.click(timeout=2000)
        except (PlaywrightError, PlaywrightTimeoutError):
            continue
        try:
            page.wait_for_timeout(1800)
            targets = [page] + [p for p in context.pages if id(p) not in known_pages]
            for tgt in targets:
                for _ in range(2):
                    final_url, records, err = _parse_current_page(
                        tgt, out_dir=out_dir, host=host
                    )
                    if records:
                        return final_url, records, None
                    last_err = err
                    if not _click_first_visible(tgt, list(_NEXT_STEP_TRIGGERS), timeout_ms=700):
                        break
                    tgt.wait_for_timeout(1200)
        except (PlaywrightError, PlaywrightTimeoutError) as e:
            last_err = f"nav deposit gagal: {e}"
            continue
    return page.url, [], last_err


def capture_payment_evidence(
    seed_domain: str,
    *,
    output_dir: str | Path | None = None,
    profile_name: str = "generic",
    identity: DummyIdentity | None = None,
    skip_register: bool = False,
    existing_username: str | None = None,
    existing_password: str | None = None,
    headed: bool = False,
    pause_on_register_seconds: float = 0.0,
    prefer_login: bool = True,
    settings: Settings | None = None,
) -> PaymentCaptureResult:
    """Buka situs, daftar/login akun uji, arahkan ke deposit, screenshot + parse PAY_*.

    Jika CAPTCHA muncul, jalankan dengan headed=True dan pause_on_register_seconds>0
    untuk menyelesaikan langkah manual sebelum lanjut.
    """
    st = settings or get_settings()
    host = seed_domain.strip().lower().removeprefix("www.")
    base_url = f"https://{host}/"
    profile = SITE_PROFILES.get(profile_name) or SITE_PROFILES["generic"]
    if "dragon222" in host:
        profile = SITE_PROFILES["dragon222"]

    out = Path(output_dir or (Path(st.evidence_dir) / "payment_capture" / host))
    ident = identity or get_team_test_identity(st)
    result = PaymentCaptureResult(
        seed_domain=host,
        base_url=base_url,
        identity=ident,
        registered=False,
        logged_in=False,
        output_dir=str(out),
    )
    timeout_ms = st.playwright_timeout_ms

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=not headed)
            context = browser.new_context(
                accept_downloads=False,
                user_agent=st.crawler_user_agent,
                viewport={"width": 1366, "height": 900},
            )
            page = context.new_page()
            page.set_default_timeout(timeout_ms)

            page.goto(base_url, wait_until="domcontentloaded", timeout=timeout_ms)
            page.wait_for_timeout(1200)
            _dismiss_popup_overlays(page)

            login_user = existing_username or ident.username
            login_pass = existing_password or ident.password

            if prefer_login and login_user and login_pass:
                _click_first_visible(page, profile.get("login_triggers", []))
                page.wait_for_timeout(500)
                result.logged_in = _login_if_requested(
                    page, profile, username=login_user, password=login_pass
                )

            if not result.logged_in and not skip_register:
                _click_first_visible(page, profile.get("register_triggers", []))
                page.wait_for_timeout(800)
                _click_first_visible(
                    page,
                    ["text=Buat Akun Baru", 'button:has-text("Buat Akun")'],
                )
                page.wait_for_timeout(500)
                _fill_register_form(page, ident)
                if pause_on_register_seconds > 0:
                    result.errors.append(
                        f"jeda {pause_on_register_seconds}s — selesaikan CAPTCHA/OTP manual"
                    )
                    page.wait_for_timeout(int(pause_on_register_seconds * 1000))
                _submit_register(page)
                page.wait_for_timeout(int(profile.get("post_register_wait_ms", 3000)))
                result.registered = True
                result.logged_in = _maybe_logged_in(page)
                if not result.logged_in:
                    result.logged_in = _login_if_requested(
                        page, profile, username=ident.username, password=ident.password
                    )

            all_records: list[ManualPaymentRecord] = []
            for rel in profile.get("deposit_paths", DEFAULT_DEPOSIT_PATHS):
                dep_url = base_url.rstrip("/") + rel
                try:
                    final_url, records, err = _capture_deposit_page(
                        page, dep_url, out_dir=out, host=host, settings=st, timeout_ms=timeout_ms
                    )
                    result.deposit_urls.append(final_url)
                    if records:
                        all_records.extend(records)
                        break
                    elif err:
                        result.errors.append(f"{dep_url}: {err}")
                except PlaywrightTimeoutError as e:
                    result.errors.append(f"timeout {dep_url}: {e}")
                except PlaywrightError as e:
                    result.errors.append(f"gagal {dep_url}: {e}")

            if not all_records:
                try:
                    final_url, records, err = _try_deposit_nav(
                        context, page, out_dir=out, host=host, timeout_ms=timeout_ms
                    )
                    result.deposit_urls.append(final_url)
                    all_records.extend(records)
                    if err and not records:
                        result.errors.append(f"nav deposit: {err}")
                except PlaywrightError as e:
                    result.errors.append(f"nav deposit gagal: {e}")

            uniq: list[ManualPaymentRecord] = []
            codes_seen: set[str] = set()
            for rec in all_records:
                if rec.item_code in codes_seen:
                    continue
                codes_seen.add(rec.item_code)
                uniq.append(rec)
            result.manual_payments = uniq
            context.close()
            browser.close()
    except PlaywrightError as e:
        result.errors.append(f"playwright: {e}")

    payload_path = out / "payment_evidence.json"
    payload_path.write_text(
        json.dumps(result.to_api_payload(), indent=2, default=str), encoding="utf-8"
    )
    return result


def write_manual_payments_json(result: PaymentCaptureResult, path: str | Path) -> Path:
    p = Path(path)
    p.write_text(
        json.dumps([m.to_api_dict() for m in result.manual_payments], indent=2, default=str),
        encoding="utf-8",
    )
    return p
