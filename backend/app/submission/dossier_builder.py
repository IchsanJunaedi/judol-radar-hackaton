"""Generator paket submission Hackathon 303: dossier.pdf (text layer via Playwright) + claims.json.

Setiap item_code hanya ditambahkan bila bukti nyatanya benar-benar terverifikasi pada halaman yang dirujuk.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

from app.ai.netra import NetraClient
from app.core.config import Settings, get_settings
from app.dossier.claim_pack import (
    claimed_codes,
    pack_claims_to_cap,
    reassign_evidence_pages,
)
from app.dossier.io_helpers import normalize_manual_payments_for_builder
from app.dossier.workflow import resolve_workflow
from app.submission.dossier_collector import (
    DossierEvidence,
    ScreenshotEvidence,
    _dedupe_payment_findings,
    collect_dossier_evidence,
)
from app.submission.dossier_items import ITEM_POINTS, POINTS_CAP_PER_CLUSTER

WIB = ZoneInfo("Asia/Jakarta")
_ITEM_POINTS = ITEM_POINTS


@dataclass
class DossierArtifact:
    seed_domain: str
    submission_id: str
    pdf_path: Path
    claims_path: Path
    pdf_size_bytes: int
    claims: dict
    total_raw_points: int
    capped_points: int
    ai_used: list[str]
    ai_tokens: int


def _esc(s: object) -> str:
    return html.escape(str(s if s is not None else "-"))


def _run_cli_cmd(args: list[str], *, timeout: int = 8) -> str | None:
    import shutil
    import subprocess
    if not shutil.which(args[0]):
        return None
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        out = (proc.stdout or "").strip()
        return out or None
    except Exception:
        return None


def _collect_cli_transcript(ev: DossierEvidence) -> tuple[str, list[str]]:
    """Jalankan curl/dig/whois pasif nyata untuk blok transkrip reproduktif di Hal. 3."""
    target_url = ev.final_url or ev.url
    host = ev.seed_domain
    blocks: list[str] = []
    used: list[str] = []

    # 1. curl -sSI
    curl_out = _run_cli_cmd(
        ["curl", "-sSI", "--max-time", "8", "-A", "Mozilla/5.0", target_url],
        timeout=10,
    )
    if curl_out:
        used.append("curl")
        keep = ("http/", "date:", "content-type:", "server:", "cf-ray:", "cf-cache-status:", "cache-control:", "vary:", "location:", "link:")
        kept_lines: list[str] = []
        for raw_line in curl_out.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            low = line.lower()
            if low.startswith("http/") or any(low.startswith(k) for k in keep):
                kept_lines.append(line[:115])
        if kept_lines:
            blocks.append(f"$ curl -sSI {target_url}\n" + "\n".join(kept_lines[:14]))
    else:
        _KEEP_HEADERS = ("date", "content-type", "server", "cf-ray", "cf-cache-status", "cache-control", "x-frame-options", "vary")
        hdr_lines = [f"GET {ev.url} -> HTTP {ev.http_status} (Final: {ev.final_url})"]
        for hk in _KEEP_HEADERS:
            if hk in ev.headers:
                hdr_lines.append(f"{hk}: {ev.headers[hk][:110]}")
        blocks.append("\n".join(hdr_lines))

    # 2. dig +short A & NS
    dig_a = _run_cli_cmd(["dig", "+short", "+time=4", "+tries=1", "A", host], timeout=6)
    if dig_a:
        used.append("dig")
        blocks.append(f"$ dig +short A {host}\n" + "\n".join(dig_a.splitlines()[:6]))
    elif ev.ips:
        blocks.append(f"# DNS A ({host}): " + ", ".join(ev.ips[:6]))

    dig_ns = _run_cli_cmd(["dig", "+short", "+time=4", "+tries=1", "NS", host], timeout=6)
    if dig_ns:
        if "dig" not in used:
            used.append("dig")
        blocks.append(f"$ dig +short NS {host}\n" + "\n".join(dig_ns.splitlines()[:6]))
    elif ev.nameservers:
        blocks.append(f"# DNS NS ({host}): " + ", ".join(ev.nameservers[:6]))

    # 3. whois (ringkas: Registrar/Creation/Updated)
    whois_out = _run_cli_cmd(["whois", host], timeout=8)
    if whois_out:
        w_lines = [
            ln.strip()[:115]
            for ln in whois_out.splitlines()
            if any(k in ln.lower() for k in ("registrar:", "creation date:", "updated date:", "registry expiry"))
        ]
        if w_lines:
            used.append("whois")
            blocks.append(
                f"$ whois {host} | grep -Ei 'registrar|created|updated'\n"
                + "\n".join(w_lines[:6])
            )

    return "\n\n".join(blocks), used


def _probe_link_alt_entries(entries: list[dict]) -> tuple[list[dict], int]:
    """Verifikasi pasif HTTP HEAD/GET untuk setiap tautan mirror di tabel LINK_ALT."""
    from concurrent.futures import ThreadPoolExecutor
    from urllib.parse import urlparse
    import httpx

    def _check(entry: dict) -> dict:
        url = str(entry.get("url") or "").strip()
        row = dict(entry)
        if not url.startswith(("http://", "https://")):
            row["http_status"] = 0
            row["valid"] = False
            row["status_label"] = "URL tidak valid"
            return row
        try:
            with httpx.Client(
                follow_redirects=False,
                timeout=7.0,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0"},
            ) as client:
                r = client.head(url)
                if r.status_code in (403, 405, 501):
                    r = client.get(url)
            code = r.status_code
            row["http_status"] = code
            if code == 200:
                row["valid"] = True
                row["status_label"] = "HTTP 200 — Valid (Aktif)"
            elif code in (301, 302, 303, 307, 308):
                loc = r.headers.get("location") or ""
                loc_host = urlparse(loc).netloc or loc[:40]
                row["valid"] = True
                row["status_label"] = f"HTTP {code} — Valid (Redirect -> {loc_host})" if loc_host else f"HTTP {code} — Valid (Redirect)"
            elif code == 403:
                row["valid"] = False
                row["status_label"] = "HTTP 403 — Terproteksi / WAF"
            else:
                row["valid"] = False
                row["status_label"] = f"HTTP {code} — Tidak Valid"
        except Exception:
            row["http_status"] = 0
            row["valid"] = False
            row["status_label"] = "Timeout / Tidak Aktif"
        return row

    if not entries:
        return [], 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        probed = list(ex.map(_check, entries))
    valid_count = sum(1 for r in probed if r.get("valid"))
    return probed, valid_count


def _build_deterministic_summary(ev: DossierEvidence) -> str:
    parts = [
        f"Situs {ev.seed_domain} aktif (HTTP {ev.http_status}) saat pemeriksaan pasif pada {ev.collected_at_human} "
        f"dengan judul \"{ev.title or '-'}\".",
    ]
    if ev.keywords_found:
        parts.append(
            f"Respons HTML mentah memuat {len(ev.keywords_found)} indikator perjudian daring "
            f"({', '.join(ev.keywords_found[:8])})."
        )
    if ev.ips or ev.rdap_registrar != "-":
        parts.append(
            f"Infrastruktur terpetakan pada IP {', '.join(ev.ips[:4]) or '-'}, "
            f"registrar {ev.rdap_registrar}, dan sertifikat TLS {ev.tls_issuer}."
        )
    if ev.favicon_mmh3 is not None or ev.pixel_ids or ev.ad_pixel_ids or ev.ga_ids or ev.gtm_ids:
        sig_bits = []
        if ev.favicon_mmh3 is not None:
            sig_bits.append(f"favicon mmh3 {ev.favicon_mmh3}")
        if ev.pixel_ids:
            sig_bits.append(f"Meta Pixel {', '.join(ev.pixel_ids)}")
        if ev.ad_pixel_ids:
            sig_bits.append(f"Ad Pixel {', '.join(ev.ad_pixel_ids)}")
        if ev.ga_ids:
            sig_bits.append(f"GA {', '.join(ev.ga_ids)}")
        if ev.gtm_ids:
            sig_bits.append(f"GTM {', '.join(ev.gtm_ids)}")
        parts.append(f"Sinyal fingerprint yang tercatat: {'; '.join(sig_bits)}.")
    return " ".join(parts)


def _apply_manual_payments(ev: DossierEvidence, manual_payments: list[dict] | None) -> None:
    if not manual_payments:
        return
    now_h = datetime.now(WIB).strftime("%d %b %Y %H:%M:%S WIB")
    for mp in normalize_manual_payments_for_builder(manual_payments):
        if mp.get("method") and mp.get("detail"):
            ev.payment_findings.append(
                {"method": str(mp["method"]), "detail": str(mp["detail"])}
            )
        shot_path = mp.get("screenshot_path")
        if not shot_path:
            continue
        p = Path(str(shot_path))
        if not p.is_file():
            continue
        png_bytes = p.read_bytes()
        if mp.get("page_url"):
            ev.deposit_url = str(mp["page_url"])
        sha = str(mp.get("screenshot_sha256") or hashlib.sha256(png_bytes).hexdigest())
        ev.screenshots.append(
            ScreenshotEvidence(
                label="Screenshot 02 — Halaman Deposit (akun uji)",
                url=str(mp.get("page_url") or ev.deposit_url or ev.url),
                captured_at_human=now_h,
                file_path=str(p),
                b64_png=base64.b64encode(png_bytes).decode("ascii"),
                sha256=sha,
            )
        )
        break
    from app.submission.evidence_enrichment import (
        build_payment_map,
        build_static_payment_map,
        filter_payment_findings,
    )

    ev.payment_findings = filter_payment_findings(_dedupe_payment_findings(ev.payment_findings))
    ev.payment_map = (
        build_payment_map(ev.payment_findings, ev.deposit_text_excerpt)
        or ev.payment_map
        or build_static_payment_map(ev.deposit_text_excerpt, ev.deposit_url)
    )


def build_dossier_package(
    seed_domain_raw: str,
    *,
    submission_id: str = "SUB-000001",
    team: str | None = None,
    contact: str | None = None,
    peer_domains: list[str] | None = None,
    abuse_tickets: list[dict] | None = None,
    manual_payments: list[dict] | None = None,
    workflow_key: str | None = None,
    pack_claims: bool | None = None,
    settings: Settings | None = None,
) -> DossierArtifact:
    """Jalankan pengumpulan bukti real -> opsional AI Netra -> render PDF text-layer + claims.json."""
    st = settings or get_settings()
    team = team or st.hackathon_team_name
    contact = contact or st.hackathon_submission_contact
    base_dir = Path(st.dossier_dir)
    base_dir.mkdir(parents=True, exist_ok=True)

    # 1. Kumpulkan bukti OSINT pasif & screenshot Playwright
    temp_slug = seed_domain_raw.strip().lower().replace("https://", "").replace("http://", "").split("/")[0].removeprefix("www.")
    out_dir = base_dir / temp_slug
    out_dir.mkdir(parents=True, exist_ok=True)

    ev = collect_dossier_evidence(
        seed_domain_raw,
        peer_domains=peer_domains,
        screenshot_out_dir=out_dir / "screenshots",
        capture_screenshots=True,
    )
    _apply_manual_payments(ev, manual_payments)

    # 2. Panggil DeepSeek Uncensored via Netra (bila NETRA_API_KEY tersedia)
    netra = NetraClient(settings=st)
    ai_used: list[str] = []
    ai_tokens = 0
    summary_text = _build_deterministic_summary(ev)
    ai_note = "NETRA_API_KEY belum diisi — ringkasan disusun secara deterministik (isi NETRA_API_KEY sebelum submit resmi)."

    if netra.is_configured:
        compact_ev = {
            "seed_domain": ev.seed_domain,
            "http_status": ev.http_status,
            "title": ev.title,
            "keywords_found": ev.keywords_found,
            "ips": ev.ips,
            "rdap_registrar": ev.rdap_registrar,
            "favicon_mmh3": ev.favicon_mmh3,
            "trackers": ev.ga_ids + ev.gtm_ids + ev.adsense_ids + ev.pixel_ids + ev.ad_pixel_ids,
            "legal_claims": [c["label"] for c in ev.legal_claims],
            "peers": [{"domain": p.domain, "shared": p.shared_signal_classes} for p in ev.peers],
            "payment_findings": ev.payment_findings,
        }
        res = netra.summarize_dossier(compact_ev)
        if res.ok and res.content:
            summary_text = res.content
            ai_used.append(res.ai_used_label)
            ai_tokens += res.prompt_tokens + res.completion_tokens
            ai_note = (
                f"DeepSeek Uncensored ({res.model}) via api.netra.sh digunakan untuk menyusun ringkasan "
                f"faktual ({ai_tokens} tokens). Seluruh klaim tetap diverifikasi deterministik terhadap respons mentah."
            )

    # 3. Tentukan halaman & klaim secara deterministik (100% sesuai bukti nyata)
    # Page 1 = Sampul, Page 2 = claims.json, Page 3 = Bukti Aktif + Shot 01, Page 4 = Elemen Judol & Fingerprint
    claims_list: list[dict] = []
    next_page = 5

    if ev.http_status in (200, 301, 302) and ev.screenshots:
        claims_list.append({"item_code": "EVID_BASIC", "evidence_page": 3})
    if ev.http_status in (200, 301, 302) and (ev.ips or ev.rdap_registrar != "-"):
        claims_list.append({"item_code": "EVID_ACTIVE", "evidence_page": 3})
    if len(ev.keywords_found) >= 2:
        claims_list.append({"item_code": "EVID_KEYWORD", "evidence_page": 4})
    if ev.rdap_registrar != "-" or ev.favicon_mmh3 is not None or ev.tls_issuer != "-":
        claims_list.append({"item_code": "EVID_FINGERPRINT", "evidence_page": 4})

    link_alt_page = None
    if len(ev.link_alt_mirrors) >= 2:
        link_alt_page = next_page
        next_page += 1
        claims_list.append({"item_code": "LINK_ALT", "evidence_page": link_alt_page})

    strong_peers = [
        p
        for p in ev.peers
        if len([c for c in p.shared_signal_classes if not c.startswith("infra(")]) >= 2
        or (
            len(p.shared_signal_classes) >= 2
            and any(not c.startswith("infra(") for c in p.shared_signal_classes)
        )
    ]
    any_signal_peers = [p for p in ev.peers if p.shared_signal_classes]
    has_cluster_page = bool(ev.peers or ev.mirror_links)
    cluster_page = None
    cluster_pages_count = 1
    _CLUSTER_ROWS_PER_PAGE = 28
    if has_cluster_page:
        cluster_page = next_page
        cluster_pages_count = max(1, (1 + len(ev.peers) + _CLUSTER_ROWS_PER_PAGE - 1) // _CLUSTER_ROWS_PER_PAGE)
        next_page += cluster_pages_count
        verified_cluster_count = 1 + len(strong_peers)
        if len(strong_peers) >= 2:
            claims_list.append({"item_code": "KLASTER_SIG2", "evidence_page": cluster_page})
            claims_list.append({"item_code": "KLASTER_3", "evidence_page": cluster_page})
            if verified_cluster_count >= 10:
                claims_list.append({"item_code": "KLASTER_10", "evidence_page": cluster_page})
            rdap_dates_present = sum(1 for p in strong_peers if p.rdap_created != "-") + (
                1 if ev.rdap_created != "-" else 0
            )
            if rdap_dates_present >= 3:
                claims_list.append({"item_code": "KLASTER_DOSSIER", "evidence_page": cluster_page})
        elif len(strong_peers) >= 1:
            claims_list.append({"item_code": "KLASTER_SIG2", "evidence_page": cluster_page})
        elif any_signal_peers or ev.mirror_links:
            claims_list.append({"item_code": "KLASTER_SIG1", "evidence_page": cluster_page})

    pay_section = bool(ev.payment_findings) or bool(ev.payment_map)
    payment_page = None
    if pay_section:
        payment_page = next_page
        next_page += 1
        methods = {pf["method"] for pf in ev.payment_findings}
        if "Bank" in methods:
            claims_list.append({"item_code": "PAY_BANK", "evidence_page": payment_page})
        if "E-wallet" in methods:
            claims_list.append({"item_code": "PAY_EWALLET", "evidence_page": payment_page})
        if "QRIS" in methods:
            claims_list.append({"item_code": "PAY_QRIS", "evidence_page": payment_page})
        if "VA" in methods:
            claims_list.append({"item_code": "PAY_VA", "evidence_page": payment_page})
        if ev.payment_map:
            claims_list.append({"item_code": "PAY_MAP", "evidence_page": payment_page})

    ads_redirect_page = None
    long_chains = [c for c in ev.ads_redirect_chains if len(c) >= 3]
    if long_chains:
        ads_redirect_page = next_page
        next_page += 1
        claims_list.append({"item_code": "ADS_REDIRECT", "evidence_page": ads_redirect_page})

    has_ads_legal_page = bool(
        ev.ga_ids
        or ev.gtm_ids
        or ev.adsense_ids
        or ev.pixel_ids
        or ev.ad_pixel_ids
        or ev.affiliate_links
        or ev.legal_claims
        or ev.store_listings
        or ev.legal_inconsistencies
    )
    ads_legal_page = None
    if has_ads_legal_page:
        ads_legal_page = next_page
        next_page += 1
        if ev.ga_ids or ev.gtm_ids or ev.adsense_ids or ev.pixel_ids or ev.ad_pixel_ids:
            claims_list.append({"item_code": "ADS_NETWORK", "evidence_page": ads_legal_page})
        audit_bits = (
            bool(ev.ga_ids)
            + bool(ev.gtm_ids)
            + bool(ev.pixel_ids or ev.adsense_ids)
            + bool(ev.ad_pixel_ids)
        )
        if audit_bits >= 2:
            claims_list.append({"item_code": "ADS_AUDIT", "evidence_page": ads_legal_page})
        if ev.store_listings:
            claims_list.append({"item_code": "ADS_STORE", "evidence_page": ads_legal_page})
        if ev.legal_claims:
            claims_list.append({"item_code": "LEGAL_CLAIM", "evidence_page": ads_legal_page})
        if ev.legal_inconsistencies:
            claims_list.append(
                {"item_code": "LEGAL_INCONSISTENT", "evidence_page": ads_legal_page}
            )

    closing_page = next_page
    valid_tickets = [t for t in (abuse_tickets or []) if t.get("ref_id")]
    if len(valid_tickets) >= 2:
        claims_list.append(
            {
                "item_code": "ACT_MULTIRAIL",
                "evidence_page": closing_page,
                "ref_id": valid_tickets[0]["ref_id"],
            }
        )
    elif valid_tickets:
        t0 = valid_tickets[0]
        code = str(t0.get("item_code") or "ACT_TICKET")
        if code not in ("ACT_TICKET", "ACT_ADUAN", "ACT_MULTIRAIL"):
            code = "ACT_TICKET"
        claims_list.append(
            {"item_code": code, "evidence_page": closing_page, "ref_id": t0["ref_id"]}
        )

    wf = resolve_workflow(workflow_key or st.dossier_workflow_default)
    do_pack = pack_claims if pack_claims is not None else st.dossier_pack_to_cap
    if do_pack:
        claims_list, total_raw, capped = pack_claims_to_cap(
            claims_list,
            cap=POINTS_CAP_PER_CLUSTER,
            drop_priority=wf.drop_priority,
        )
        claims_list = reassign_evidence_pages(claims_list, klaster_pages=cluster_pages_count)
    else:
        total_raw = sum(_ITEM_POINTS.get(c["item_code"], (0, "", ""))[0] for c in claims_list)
        capped = min(POINTS_CAP_PER_CLUSTER, total_raw)

    final_codes = claimed_codes(claims_list)
    link_alt_page = next(
        (c["evidence_page"] for c in claims_list if c["item_code"] == "LINK_ALT"),
        None,
    )
    cluster_page = next(
        (c["evidence_page"] for c in claims_list if c["item_code"].startswith("KLASTER")),
        None,
    )
    payment_page = next(
        (c["evidence_page"] for c in claims_list if c["item_code"].startswith("PAY_")),
        None,
    )
    ads_redirect_page = next(
        (c["evidence_page"] for c in claims_list if c["item_code"] == "ADS_REDIRECT"),
        None,
    )
    ads_legal_page = next(
        (
            c["evidence_page"]
            for c in claims_list
            if c["item_code"] in ("ADS_NETWORK", "ADS_AUDIT", "LEGAL_CLAIM", "LEGAL_INCONSISTENT")
        ),
        None,
    )
    has_cluster_page = cluster_page is not None
    has_payment_page = payment_page is not None
    has_ads_legal_page = ads_legal_page is not None
    show_act_section = any(c.startswith("ACT_") for c in final_codes)

    closing_text = (
        "Kami menyatakan seluruh bukti pada dossier ini diambil secara pasif dari sumber publik "
        "apa adanya, tanpa modifikasi DOM dan tanpa mengklaim item yang tidak didukung halaman bukti."
    )
    if netra.is_configured:
        cr = netra.closing_note(
            seed_domain=ev.seed_domain,
            claim_codes=[c["item_code"] for c in claims_list],
            payment_map=ev.payment_map,
            act_present=show_act_section,
        )
        if cr.ok and cr.content:
            closing_text = cr.content
            if cr.ai_used_label not in ai_used:
                ai_used.append(cr.ai_used_label)
            ai_tokens += cr.prompt_tokens + cr.completion_tokens

    cluster_claim_domains = [p.domain for p in ev.peers if p.shared_signal_classes] or [p.domain for p in ev.peers]
    cli_transcript, cli_tools = _collect_cli_transcript(ev)
    tools_used = list(dict.fromkeys([*cli_tools, "httpx", "dnspython", "RDAP", "TLS", "Playwright", "JUDOL RADAR"]))
    if ev.urlscan_permalink:
        tools_used.append("urlscan.io")

    def make_claims_obj() -> dict:
        return {
            "submission_id": submission_id,
            "team": team,
            "seed_domain": ev.seed_domain,
            "category_claim": "judol",
            "found_at": ev.collected_at_iso,
            "claims": claims_list,
            "cluster_claim": cluster_claim_domains[:50],
            "tools_used": tools_used,
            "ai_used": ai_used,
            "contact": contact,
        }

    def claims_section(obj: dict) -> str:
        return f"""
    <section class="page">
      <h2>1. Blok Klaim Terstruktur (claims.json)</h2>
      <p>Blok berikut disalin persis dari berkas <code>claims.json</code> yang dikirim bersama dossier ini.</p>
      <pre>{_esc(json.dumps(obj, indent=2, ensure_ascii=False))}</pre>
    </section>
    """

    claims_obj = make_claims_obj()
    claims_path = out_dir / "claims.json"

    # 4. Bangun HTML dengan layout bersih mirip contoh-submission.pdf (1 section = 1 halaman pasti)
    def render_claim_rows() -> str:
        rows = []
        for c in claims_list:
            pts, cls_name, desc = _ITEM_POINTS.get(c["item_code"], (0, "AUTO", "-"))
            rows.append(
                f"<tr><td><code>{_esc(c['item_code'])}</code></td>"
                f"<td>{_esc(cls_name)}</td><td>{_esc(desc)}</td>"
                f"<td class='num'>{pts}</td><td>Hal. {c['evidence_page']}</td></tr>"
            )
        rows.append(
            f"<tr class='total'><td colspan='3'><b>Total klaim (cap 20 poin/klaster)</b></td>"
            f"<td class='num'><b>{total_raw} -> {capped}</b></td><td>-</td></tr>"
        )
        return "\n".join(rows)

    pages_html: list[str] = []

    # PAGE 1: SAMPUL (LaTeX article + booktabs style)
    pages_html.append(f"""
    <section class="page">
      <div class="cover-head">
        <div class="kicker">HACKATHON 303 | BERANTAS WEB ILEGAL DI INDO</div>
        <div class="kicker-sub">IMPHNEN | didukung AMD dan Netra Runtime</div>
        <h1>Dossier Temuan</h1>
        <div class="cover-domain">{_esc(ev.seed_domain)}</div>
      </div>
      <div class="meta-box">
        <table class="meta">
          <tr><th>Submission ID</th><td>{_esc(submission_id)}</td><th>Kategori</th><td>Judi daring (judol)</td></tr>
          <tr><th>Tim</th><td>{_esc(team)}</td><th>Waktu temuan</th><td>{_esc(ev.collected_at_human)}</td></tr>
          <tr><th>Seed domain</th><td><code>{_esc(ev.seed_domain)}</code></td><th>Status HTTP</th><td>HTTP {ev.http_status}</td></tr>
          <tr><th>Klaster</th><td>{len(ev.peers) + 1} domain terverifikasi ({len(strong_peers)} peer &ge;2 kelas sinyal)</td><th>Kontak</th><td>{_esc(contact)}</td></tr>
        </table>
      </div>

      <h2>Ringkasan</h2>
      <p>{_esc(summary_text)}</p>

      <h2>Klaim Item dan Poin</h2>
      <table>
        <thead><tr><th>item_code</th><th>Kelas</th><th>Dasar Klaim</th><th class="num">Poin</th><th>Bukti</th></tr></thead>
        <tbody>{render_claim_rows()}</tbody>
      </table>

      <h2>Pernyataan Integritas &amp; Metode AI</h2>
      <ul>
        <li>Seluruh bukti diambil secara pasif (read-only GET/DNS/RDAP/TLS/Playwright) langsung dari situs tanpa modifikasi DOM.</li>
        <li>Tidak ada data pribadi sensitif (NIK, nomor HP korban, kredensial mentah) yang dicantumkan.</li>
        <li>{_esc(ai_note)}</li>
      </ul>
    </section>
    """)

    # PAGE 2: CLAIMS.JSON
    pages_html.append(claims_section(claims_obj))

    # PAGE 3: BUKTI AKTIF & SCREENSHOT 01 (Header ringkas agar tidak meluber ke halaman 4)
    hdr_snippet = cli_transcript
    shot1_html = "<p class='muted'>Screenshot tidak tersedia.</p>"
    if ev.screenshots:
        s1 = ev.screenshots[0]
        shot1_html = f"""
        <div class="shot-box">
          <div class="shot-bar"><b>{_esc(s1.label)}</b> &middot; URL: <code>{_esc(s1.url)}</code> &middot; {_esc(s1.captured_at_human)} &middot; SHA-256: <code>{_esc(s1.sha256[:16])}</code></div>
          <img src="data:image/png;base64,{s1.b64_png}" alt="Screenshot 01" style="max-height:92mm" />
        </div>
        """
    pages_html.append(f"""
    <section class="page">
      <h2>2. Bukti Situs Aktif Saat Diperiksa (EVID_BASIC &amp; EVID_ACTIVE)</h2>
      <pre>{_esc(hdr_snippet)}</pre>
      <table>
        <tr><th style="width:28%">IP Publik (A)</th><td>{_esc(', '.join(ev.ips) or '-')}</td></tr>
        <tr><th>Nameserver (NS)</th><td>{_esc(', '.join(ev.nameservers) or '-')}</td></tr>
        <tr><th>Registrar (RDAP)</th><td>{_esc(ev.rdap_registrar)} (Abuse: {_esc(ev.rdap_abuse_email)})</td></tr>
        <tr><th>Tanggal Registrasi</th><td>Created: {_esc(ev.rdap_created)} | Updated: {_esc(ev.rdap_updated)}</td></tr>
        <tr><th>TLS Issuer &amp; SAN</th><td>{_esc(ev.tls_issuer)} | SAN: {_esc(', '.join(ev.tls_san[:8]) or '-')}</td></tr>
        <tr><th>Permalink urlscan.io</th><td>{_esc(ev.urlscan_permalink or 'Belum terindeks di urlscan.io saat pemeriksaan')}</td></tr>
      </table>
      {shot1_html}
    </section>
    """)

    # PAGE 4: ELEMEN JUDOL & FINGERPRINT
    pages_html.append(f"""
    <section class="page">
      <h2>3. Elemen Judi Daring Terverifikasi (EVID_KEYWORD)</h2>
      <table>
        <tr><th style="width:28%">Judul Halaman (&lt;title&gt;)</th><td>{_esc(ev.title or '-')}</td></tr>
        <tr><th>Kata Kunci Terdeteksi</th><td>{_esc(', '.join(ev.keywords_found) or '-')}</td></tr>
        <tr><th>Kutipan Teks Mentah</th><td>{_esc(ev.text_excerpt[:550])}</td></tr>
      </table>

      <h2>4. Fingerprint Infrastruktur &amp; Aplikasi (EVID_FINGERPRINT)</h2>
      <table>
        <tr><th style="width:28%">Favicon Hash (mmh3)</th><td><code>{_esc(ev.favicon_mmh3 if ev.favicon_mmh3 is not None else '-')}</code> ({_esc(ev.favicon_url or '-')})</td></tr>
        <tr><th>Server / CDN</th><td>{_esc(ev.headers.get('server', '-'))} | cf-ray: {_esc(ev.headers.get('cf-ray', '-'))}</td></tr>
        <tr><th>Registrar &amp; Status</th><td>{_esc(ev.rdap_registrar)} | {_esc(', '.join(ev.rdap_status) or '-')}</td></tr>
        <tr><th>TLS Validity</th><td>{_esc(ev.tls_not_before)} s/d {_esc(ev.tls_not_after)}</td></tr>
        <tr><th>Pelacak Terdeteksi</th><td>GA: {_esc(', '.join(ev.ga_ids) or '-')} | GTM: {_esc(', '.join(ev.gtm_ids) or '-')} | AdSense: {_esc(', '.join(ev.adsense_ids) or '-')} | Pixel: {_esc(', '.join(ev.pixel_ids) or '-')} | Ad Pixel: {_esc(', '.join(ev.ad_pixel_ids) or '-')} | LiveChat: {_esc(', '.join(ev.livechat_ids) or '-')}</td></tr>
        <tr><th>Passive Paths</th><td>/robots.txt: HTTP {_esc(ev.passive_paths.get('/robots.txt', {}).get('status', '-'))} | /sitemap.xml: HTTP {_esc(ev.passive_paths.get('/sitemap.xml', {}).get('status', '-'))}</td></tr>
      </table>
    </section>
    """)

    if link_alt_page is not None:
        valid_mirror_count = 0
        if ev.link_alt_sources:
            probed_entries, valid_mirror_count = _probe_link_alt_entries(ev.link_alt_sources[:20])
            mirrors_rows = "".join(
                f"<tr><td><code>{_esc(e.get('host', ''))}</code></td>"
                f"<td>{_esc(e.get('url', ''))}</td>"
                f"<td>{_esc(e.get('source', ''))}</td>"
                f"<td><code>{_esc(e.get('status_label', '-'))}</code></td></tr>"
                for e in probed_entries
            )
            mirrors_table = (
                "<table class=\"compact\"><thead><tr><th>Domain mirror / alternatif</th>"
                "<th>URL tertaut</th><th>Sumber bukti</th><th>Status &amp; Kode Response</th></tr></thead>"
                f"<tbody>{mirrors_rows}</tbody></table>"
            )
        else:
            mirrors_rows = "".join(
                f"<tr><td><code>{_esc(m)}</code></td></tr>" for m in ev.link_alt_mirrors[:20]
            )
            mirrors_table = (
                "<table><thead><tr><th>Domain mirror / alternatif</th></tr></thead>"
                f"<tbody>{mirrors_rows}</tbody></table>"
            )
        shot_link = next((s for s in ev.screenshots if "Link Alternatif" in s.label), None)
        shot_link_html = ""
        if shot_link:
            shot_link_html = f"""
            <div class="shot-box">
              <div class="shot-bar"><b>{_esc(shot_link.label)}</b> &middot; <code>{_esc(shot_link.url)}</code> &middot; {_esc(shot_link.captured_at_human)}</div>
              <img src="data:image/png;base64,{shot_link.b64_png}" alt="Link alternatif" style="max-height:76mm" />
            </div>
            """
        valid_summary = (
            f" &middot; terverifikasi aktif/redirect: <b>{valid_mirror_count}/{len(ev.link_alt_sources[:20])}</b>"
            if ev.link_alt_sources
            else ""
        )
        pages_html.append(f"""
        <section class="page">
          <h2>Halaman Link Alternatif (LINK_ALT)</h2>
          <p>URL: <code>{_esc(ev.link_alt_url or '-')}</code> &middot; mirror/host terdaftar: <b>{len(ev.link_alt_mirrors)}</b>{valid_summary}</p>
          <p class="muted"><b>Metode ekstraksi &amp; verifikasi:</b> tautan diekstrak secara pasif dari HTML DOM (teks/tombol &quot;LINK ALTERNATIF&quot;, redirect resmi seed domain, serta sub-halaman <code>/page/link-alternatif</code>), disaring dari host platform umum (LiveChat, Play Store, CDN, sosmed), lalu diverifikasi ulang dengan HTTP <code>HEAD</code>/<code>GET</code> pasif (<code>httpx</code>) untuk mencatat kode respons dan status validitas masing-masing mirror.</p>
          {mirrors_table}
          {shot_link_html}
        </section>
        """)

    # PAGE KLASTER (OPSIONAL)
    if has_cluster_page:
        peer_rows = [
            f"<tr><td><code>{_esc(ev.seed_domain)}</code> (seed)</td><td>HTTP {ev.http_status}</td>"
            f"<td>{_esc(ev.rdap_created[:10] if ev.rdap_created != '-' else '-')}</td>"
            f"<td><code>{_esc(ev.favicon_mmh3 if ev.favicon_mmh3 is not None else '-')}</code></td>"
            f"<td>{_esc(', '.join(ev.ga_ids + ev.gtm_ids + ev.pixel_ids + ev.livechat_ids) or '-')}</td>"
            f"<td>seed utama</td></tr>"
        ]
        for p in ev.peers:
            tr_short = ", ".join(p.trackers[:2]) + (f" (+{len(p.trackers)-2})" if len(p.trackers) > 2 else "")
            peer_rows.append(
                f"<tr><td class='nowrap'><code>{_esc(p.domain)}</code></td><td class='nowrap'>{p.http_status}</td>"
                f"<td class='nowrap'>{_esc(p.rdap_created[:10] if p.rdap_created != '-' else '-')}</td>"
                f"<td class='nowrap'><code>{_esc(p.favicon_mmh3 if p.favicon_mmh3 is not None else '-')}</code></td>"
                f"<td>{_esc(tr_short or '-')}</td>"
                f"<td>{_esc(', '.join(p.shared_signal_classes) or p.note or '-')}</td></tr>"
            )
        shot_cluster_html = ""
        if len(ev.screenshots) >= 2 and "Klaster" in ev.screenshots[1].label:
            s2 = ev.screenshots[1]
            shot_cluster_html = f"""
            <div class="shot-box">
              <div class="shot-bar"><b>{_esc(s2.label)}</b> &middot; URL: <code>{_esc(s2.url)}</code> &middot; {_esc(s2.captured_at_human)} &middot; SHA-256: <code>{_esc(s2.sha256[:16])}</code></div>
              <img src="data:image/png;base64,{s2.b64_png}" alt="Screenshot Klaster" style="max-height:60mm" />
            </div>
            """
        mirror_html = ""
        if ev.mirror_links:
            mirror_html = "<p style='font-size:8pt;margin:4px 0'><b>Tautan Mirror / Portal:</b> " + ", ".join(f"<code>{_esc(m)}</code>" for m in ev.mirror_links[:5]) + "</p>"
        chunks = [
            peer_rows[i : i + _CLUSTER_ROWS_PER_PAGE]
            for i in range(0, len(peer_rows), _CLUSTER_ROWS_PER_PAGE)
        ] or [[]]
        for c_idx, chunk in enumerate(chunks, 1):
            is_first = c_idx == 1
            is_last = c_idx == len(chunks)
            heading = (
                "5. Klaster Operator, Timeline Rotasi RDAP &amp; Sinyal Lintas Kelas"
                if is_first
                else f"5. Klaster Operator (Lanjutan {c_idx}/{len(chunks)})"
            )
            intro = (
                f"<p style='font-size:8.5pt'>Total terverifikasi: <b>{1 + len(strong_peers)} domain</b> dengan &ge;2 kelas sinyal independen (Favicon mmh3, Tracker ID, TLS SAN). IP CDN dan NS Cloudflare tidak dipakai sebagai bukti tunggal.</p>"
                if is_first
                else ""
            )
            pages_html.append(f"""
        <section class="page">
          <h2>{heading}</h2>
          {intro}
          <table class="compact">
            <thead><tr><th>Domain</th><th>HTTP</th><th>RDAP</th><th>Favicon mmh3</th><th>Tracker ID</th><th>Sinyal Bersama</th></tr></thead>
            <tbody>{''.join(chunk)}</tbody>
          </table>
          {mirror_html if is_last else ''}
          {shot_cluster_html if is_last else ''}
        </section>
        """)

    # PAGE 6: PEMBAYARAN (OPSIONAL)
    if has_payment_page:
        pay_rows = "".join(
            f"<tr><td>{_esc(pf['method'])}</td><td><code>{_esc(pf['detail'])}</code></td></tr>"
            for pf in ev.payment_findings
        )
        shot_dep_html = ""
        dep_shot = next((s for s in ev.screenshots if "Deposit" in s.label), None)
        if dep_shot:
            shot_dep_html = f"""
            <div class="shot-box">
              <div class="shot-bar"><b>{_esc(dep_shot.label)}</b> &middot; URL: <code>{_esc(dep_shot.url)}</code> &middot; Diambil: {_esc(dep_shot.captured_at_human)}</div>
              <img src="data:image/png;base64,{dep_shot.b64_png}" alt="Screenshot Deposit" />
            </div>
            """
        pages_html.append(f"""
        <section class="page">
          <h2>6. Instrumen Pembayaran Publik ({_esc(ev.deposit_url)})</h2>
          <table>
            <thead><tr><th>Metode</th><th>Detail Terpampang Publik</th></tr></thead>
            <tbody>{pay_rows or "<tr><td colspan='2'>Lihat peta pembayaran di bawah.</td></tr>"}</tbody>
          </table>
          {"<h2>Peta Pembayaran (PAY_MAP)</h2><table>"
           + f"<tr><th>Halaman sumber</th><td><code>{_esc((ev.payment_map or {}).get('source_url') or ev.deposit_url)}</code></td></tr>"
           + f"<tr><th>Instrumen</th><td>{_esc(ev.payment_map.get('instruments','') if ev.payment_map else '')}</td></tr>"
           + f"<tr><th>Minimal deposit</th><td>{_esc((ev.payment_map or {}).get('min_deposit') or '-')}</td></tr>"
           + f"<tr><th>Jam operasi</th><td>{_esc((ev.payment_map or {}).get('hours') or '-')}</td></tr>"
           + f"<tr><th>Indikasi PG</th><td>{_esc((ev.payment_map or {}).get('pg_hint') or '-')}</td></tr>"
           + f"<tr><th>Kekuatan bukti</th><td>{int((ev.payment_map or {}).get('score') or 0)}/4 sinyal (instrumen, jam, minimum, PG/QRIS)</td></tr>"
           + "</table>" if ev.payment_map else ""}
          {"<h2>Kutipan Mentah Halaman Pembayaran</h2><pre>" + _esc((ev.payment_map or {}).get('excerpt', '')[:700]) + "</pre>" if ev.payment_map else ""}
          <p style="font-size:8pt">PAY_* hanya diklaim jika detail publik jelas (mis. NMID/nomor rekening), bukan label generik.</p>
          {shot_dep_html}
        </section>
        """)

    if ads_redirect_page is not None:
        chains_html = ""
        for i, chain in enumerate(long_chains[:4], 1):
            hops = "".join(f"<li><code>{_esc(u)}</code></li>" for u in chain)
            chains_html += f"<p><b>Rantai {i}</b> ({len(chain)} hop)</p><ol>{hops}</ol>"
        pages_html.append(f"""
        <section class="page">
          <h2>Rantai Pengalihan Iklan / Afiliasi (ADS_REDIRECT)</h2>
          {chains_html}
        </section>
        """)

    if has_ads_legal_page:
        legal_rows = "".join(
            f"<tr><td>{_esc(lc['label'])}</td><td>{_esc(lc['note'])}</td></tr>"
            for lc in ev.legal_claims
        ) or "<tr><td colspan='2'>Tidak ada klaim lisensi terdeteksi.</td></tr>"
        inc_rows = "".join(
            f"<tr><td>{_esc(x['label'])}</td><td>{_esc(x['note'])}</td></tr>"
            for x in ev.legal_inconsistencies
        )
        store_rows = "".join(
            f"<tr><td>{_esc(s.get('kind',''))}</td><td><code>{_esc(s.get('url') or s.get('label'))}</code></td></tr>"
            for s in ev.store_listings
        )
        pages_html.append(f"""
        <section class="page">
          <h2>Jaringan Iklan, Pelacak &amp; Afiliasi</h2>
          <table>
            <tr><th style="width:28%">Google Analytics / GTM</th><td>GA: {_esc(', '.join(ev.ga_ids) or '-')} | GTM: {_esc(', '.join(ev.gtm_ids) or '-')}</td></tr>
            <tr><th>AdSense / Meta Pixel</th><td>AdSense: {_esc(', '.join(ev.adsense_ids) or '-')} | Meta Pixel: {_esc(', '.join(ev.pixel_ids) or '-')}</td></tr>
            <tr><th>TikTok / Google Ads / X Pixel</th><td>{_esc(', '.join(ev.ad_pixel_ids) or '-')}</td></tr>
            <tr><th>Tautan Afiliasi / Redirector</th><td>{_esc(', '.join(ev.affiliate_links[:6]) or '-')}</td></tr>
          </table>
          <h2>Klaim Legal yang Tercantum</h2>
          <table>
            <thead><tr><th>Klaim / Badge</th><th>Observasi</th></tr></thead>
            <tbody>{legal_rows}</tbody>
          </table>
          {"<h2>Inkonsistensi Klaim Legal (LEGAL_INCONSISTENT)</h2><table><thead><tr><th>Klaim</th><th>Observasi</th></tr></thead><tbody>" + inc_rows + "</tbody></table>" if inc_rows else ""}
          {"<h2>APK / Play Store (ADS_STORE)</h2><table><thead><tr><th>Jenis</th><th>URL / Package</th></tr></thead><tbody>" + store_rows + "</tbody></table>" if store_rows else ""}
        </section>
        """)

    # CLOSING & ACTIONS PAGE (ACT hanya jika diklaim; tanpa tiket = penutup singkat)
    ticket_rows = "".join(
        f"<tr><td>{_esc(t.get('channel','-'))}</td><td>{_esc(t.get('target','-'))}</td>"
        f"<td><code>{_esc(t.get('ref_id','-'))}</code></td><td>{_esc(t.get('status','Terkirim'))}</td></tr>"
        for t in valid_tickets
    )
    if not show_act_section:
        ticket_rows = ""
    act_shots_html = ""
    if show_act_section:
        shot_parts: list[str] = []
        for idx, t in enumerate(valid_tickets, 1):
            sp = t.get("screenshot_path")
            if not sp:
                continue
            p = Path(str(sp))
            if not p.is_file():
                continue
            try:
                b64 = base64.b64encode(p.read_bytes()).decode("ascii")
            except Exception:
                continue
            ch = _esc(t.get("channel") or "abuse")
            rid = _esc(t.get("ref_id") or "-")
            purl = _esc(t.get("page_url") or "-")
            cap = _esc(str(t.get("captured_at") or ev.collected_at_human))
            shot_parts.append(
                f"""
      <div class="shot-box">
        <div class="shot-bar"><b>Bukti Tiket #{idx} ({ch} &middot; Ref: {rid})</b> &middot; URL: <code>{purl}</code> &middot; {cap}</div>
        <img src="data:image/png;base64,{b64}" alt="Bukti Tiket {idx}" style="max-height:80mm" />
      </div>
                """
            )
        act_shots_html = "".join(shot_parts)

    act_block = ""
    if show_act_section and ticket_rows:
        act_block = f"""
      <table>
        <thead><tr><th>Jalur</th><th>Tujuan</th><th>Ref ID</th><th>Status</th></tr></thead>
        <tbody>{ticket_rows}</tbody>
      </table>
      {act_shots_html}
        """
    dns_baseline = (
        f"Aktif, A record merespons ({', '.join(ev.ips[:4])}). Belum NXDOMAIN."
        if ev.ips
        else "Belum ada A record terdeteksi saat pemeriksaan."
    )
    http_baseline = f"HTTP {ev.http_status} pada {ev.final_url or ev.url} ({ev.collected_at_human})."
    store_baseline = (
        f"Terdeteksi {len(ev.store_listings)} artefak APK/Play Store ({', '.join((a.get('url') or a.get('label') or '')[:60] for a in ev.store_listings[:2])})."
        if getattr(ev, "store_listings", None)
        else "Tidak ada listing Play Store/APK yang diklaim pada saat submit."
    )
    status_efek_block = f"""
      <h2>Status Efek pada Saat Submit</h2>
      <table>
        <tr><th style="width:24%">Safe Browsing</th><td>Belum ditandai pada saat submit. Tidak diklaim poin 5.</td></tr>
        <tr><th>HTTP / Situs</th><td>{_esc(http_baseline)}</td></tr>
        <tr><th>DNS</th><td>{_esc(dns_baseline)}</td></tr>
        <tr><th>APK / Play Store</th><td>{_esc(store_baseline)}</td></tr>
      </table>
      <p class="muted" style="font-size:8pt">Item poin 5 tidak diklaim pada submit karena belum ada perubahan status. Klaim akan diperbarui di fase audit bila tersedia bukti.</p>
    """
    pages_html.append(f"""
    <section class="page">
      <h2>{'Laporan Tindakan &amp; ' if show_act_section else ''}Status Efek &amp; Catatan Penutup</h2>
      {act_block}
      {status_efek_block}
      <h2>Catatan Penutup</h2>
      <div class="box">
        <b>Pernyataan Penutup:</b> {_esc(closing_text)}
        <br/><br/>
        <b>{_esc(team)}</b> &middot; {_esc(contact)} &middot; {_esc(ev.collected_at_human)}
      </div>
    </section>
    """)

    _css = """
  @page { size: A4; margin: 18mm 16mm 18mm 16mm; }
  body {
    font-family: 'Liberation Serif', 'Times New Roman', Times, serif;
    color: #000000;
    font-size: 10pt;
    line-height: 1.42;
    margin: 0;
  }
  .page { page-break-after: always; }
  .page:last-child { page-break-after: auto; }
  .cover-head { text-align: center; margin: 2px 0 12px 0; }
  .kicker { font-size: 8.5pt; font-weight: 700; letter-spacing: 0.04em; color: #000; text-transform: uppercase; margin-bottom: 2px; }
  .kicker-sub { font-size: 8.5pt; color: #000; margin-bottom: 10px; }
  h1 { font-size: 17pt; font-weight: 700; color: #000; margin: 0 0 3px 0; border: none; padding: 0; }
  .cover-domain { font-size: 11pt; font-weight: 400; color: #000; margin-bottom: 6px; }
  .meta-box {
    background: #f6f6f6;
    border: 0.6pt solid #bdbdbd;
    padding: 6px 10px;
    margin: 6px 0 12px 0;
  }
  h2 {
    font-size: 11pt;
    font-weight: 700;
    margin: 13px 0 6px 0;
    color: #000;
    border-bottom: none;
    padding-bottom: 0;
  }
  p { margin: 0 0 7px 0; text-align: justify; }
  ul { margin: 4px 0 8px 18px; padding: 0; }
  li { margin-bottom: 3px; text-align: justify; }
  table {
    width: 100%;
    border-collapse: collapse;
    margin: 5px 0 9px 0;
    font-size: 8.8pt;
    border-top: 1.1pt solid #000;
    border-bottom: 1.1pt solid #000;
  }
  table.meta {
    border: none;
    margin: 0;
    font-size: 8.8pt;
  }
  table.meta th, table.meta td {
    border: none;
    background: transparent;
    color: #000;
    padding: 2px 6px;
  }
  table.meta th { font-weight: 700; width: 17%; white-space: nowrap; }
  table.compact { font-size: 6.5pt; line-height: 1.15; }
  table.compact th, table.compact td { padding: 1.5px 3.5px; }
  .nowrap { white-space: nowrap; }
  th, td {
    border: none;
    padding: 3px 5px;
    text-align: left;
    vertical-align: top;
    word-break: break-word;
    color: #000;
  }
  thead th {
    background: #fff;
    color: #000;
    font-weight: 700;
    border-bottom: 0.6pt solid #000;
  }
  table.compact tbody tr td { border-bottom: 0.25pt solid #e2e2e2; }
  table.compact tbody tr:last-child td { border-bottom: none; }
  td.num, th.num { text-align: right; }
  tr.total td {
    background: #fff;
    border-top: 0.6pt solid #000;
    font-weight: 700;
  }
  code {
    font-family: 'Liberation Mono', 'Courier New', monospace;
    font-size: 7.8pt;
    background: transparent;
    color: #000;
    padding: 0;
  }
  pre {
    font-family: 'Liberation Mono', 'Courier New', monospace;
    font-size: 7.5pt;
    line-height: 1.32;
    background: #fff;
    color: #000;
    border: none;
    padding: 2px 0;
    margin: 4px 0 8px 0;
    white-space: pre-wrap;
    word-break: break-all;
  }
  .shot-box {
    border: 0.6pt solid #bdbdbd;
    margin-top: 8px;
    background: #f6f6f6;
    page-break-inside: avoid;
  }
  .shot-bar {
    background: #f6f6f6;
    color: #000;
    font-size: 8pt;
    font-style: italic;
    padding: 4px 8px;
    border-bottom: 0.5pt solid #cccccc;
  }
  .shot-bar code { background: transparent; color: #000; font-style: normal; }
  .shot-box img { display: block; width: 100%; height: auto; max-height: 112mm; object-fit: contain; background: #fff; }
  .box {
    margin-top: 10px;
    padding: 8px 10px;
    border: 0.6pt solid #bdbdbd;
    background: #f6f6f6;
    font-size: 9pt;
    color: #000;
  }
  .muted { color: #000; font-style: italic; }
"""

    def _doc(body: str) -> str:
        return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8" />
<title>Dossier {_esc(ev.seed_domain)}</title>
<style>{_css}</style>
</head>
<body>
{body.replace('\u2014', '-')}
</body>
</html>"""

    def _render_pdf(html_text: str, target: Path) -> None:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.set_content(html_text, wait_until="load")
                page.pdf(
                    path=str(target),
                    format="A4",
                    print_background=True,
                    display_header_footer=True,
                    header_template=(
                        "<div style=\"font-family:'Liberation Serif','Times New Roman',serif;font-size:8pt;color:#000;width:100%;margin:0 16mm;padding-bottom:2px;border-bottom:0.6pt solid #000;display:flex;justify-content:space-between;\">"
                        f"<span>{_esc(submission_id)} | {_esc(ev.seed_domain)}</span><span>{_esc(team)}</span></div>"
                    ),
                    footer_template=(
                        "<div style=\"font-family:'Liberation Serif','Times New Roman',serif;font-size:8pt;color:#555;width:100%;margin:0 16mm;display:flex;justify-content:space-between;\">"
                        "<span>Hackathon 303 | IMPHNEN | IMPHNEN 2026</span>"
                        "<span>Halaman <span class='pageNumber'></span> / <span class='totalPages'></span></span></div>"
                    ),
                    margin={"top": "18mm", "bottom": "18mm", "left": "16mm", "right": "16mm"},
                )
                page.close()
            finally:
                browser.close()

    def _pdf_page_count(target: Path) -> int:
        data = target.read_bytes()
        found = len(re.findall(rb"/Type\s*/Page[^s]", data))
        return max(1, found)

    # Ukur halaman nyata untuk sampul dan blok claims.json: keduanya bisa meluber
    # sehingga semua nomor halaman bukti harus digeser agar cocok dengan PDF.
    cover_probe = out_dir / "_probe_cover.pdf"
    head_probe = out_dir / "_probe_head.pdf"
    _render_pdf(_doc(pages_html[0]), cover_probe)
    _render_pdf(_doc(pages_html[0] + pages_html[1]), head_probe)
    cover_pages = _pdf_page_count(cover_probe)
    claims_pages = max(1, _pdf_page_count(head_probe) - cover_pages)
    page_offset = (cover_pages - 1) + (claims_pages - 1)
    cover_probe.unlink(missing_ok=True)
    head_probe.unlink(missing_ok=True)

    if page_offset:
        claims_list = reassign_evidence_pages(claims_list, offset=page_offset, klaster_pages=cluster_pages_count)
        pages_html[0] = re.sub(
            r"Hal\. (\d+)",
            lambda m: f"Hal. {int(m.group(1)) + page_offset}",
            pages_html[0],
        )
        claims_obj = make_claims_obj()
        pages_html[1] = claims_section(claims_obj)

    claims_path.write_text(json.dumps(claims_obj, indent=2, ensure_ascii=False), encoding="utf-8")

    full_html = _doc("".join(pages_html))
    pdf_path = out_dir / "dossier.pdf"
    _render_pdf(full_html, pdf_path)

    return DossierArtifact(
        seed_domain=ev.seed_domain,
        submission_id=submission_id,
        pdf_path=pdf_path,
        claims_path=claims_path,
        pdf_size_bytes=pdf_path.stat().st_size,
        claims=claims_obj,
        total_raw_points=total_raw,
        capped_points=capped,
        ai_used=ai_used,
        ai_tokens=ai_tokens,
    )
