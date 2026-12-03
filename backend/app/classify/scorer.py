"""Risk scorer terstruktur & alasan untuk prioritas investigasi reviewer.

Aturan domain wajib:
- Risk score = prioritas investigasi, BUKAN bukti atau keputusan akhir.
- Jangan pernah gunakan istilah 'valid' atau 'terbukti judol'; gunakan 'kandidat'/'diduga'.
"""

import re
from dataclasses import dataclass, field
from enum import StrEnum

from app.ads.analyzer import AdAnalysisReport
from app.classify.fp_detector import (
    FalsePositiveSignal,
    detect_false_positives,
    detect_institutional_victim,
)
from app.classify.indonesia import detect_indonesia_target
from app.classify.rules import SignalHit, evaluate_positive_signals
from app.crawler.parser import ParsedPage
from app.crawler.redirect import RedirectSummary
from app.discovery.base import ConfidenceLevel
from app.providers.analyzer import ProviderFingerprintReport

RISK_SCORE_DISCLAIMER = (
    "Risk score hanya untuk prioritas investigasi reviewer, bukan bukti atau keputusan akhir."
)

# Batas kontribusi maks per kategori agar keyword stuffing tunggal tidak otomatis skor 100.
_CATEGORY_CAPS: dict[str, float] = {
    "gambling_core": 45.0,
    "transactional_ops": 30.0,
    "domain_url": 12.0,
    "page_structure": 28.0,
    "provider_fingerprint": 25.0,
    "waf_block": 28.0,
}

_CF_CHALLENGE_PHRASES = (
    "just a moment",
    "attention required! | cloudflare",
    "cf-browser-verification",
    "checking your browser before accessing",
    "enable javascript and cookies to continue",
)
_DOMAIN_JUDOL_HINT_RE = re.compile(
    r"(slot|togel|toto|gacor|maxwin|hok[iy]|cuan|jud[io]|rtp|168|138|303)",
    re.IGNORECASE,
)


class PriorityBand(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class ClassificationResult:
    url: str
    host: str | None
    risk_score: float
    raw_positive_score: float
    fp_penalty: float
    priority: PriorityBand
    suspected_operator: bool
    likely_false_positive: bool
    # Indikasi domain institusi disusupi konten judol (kemungkinan korban, bukan operator).
    possible_hijack_victim: bool = False
    is_indonesia_target: bool = True
    filtered_non_indonesia: bool = False
    indonesia_signals: list[str] = field(default_factory=list)
    non_indonesia_signals: list[str] = field(default_factory=list)
    false_positive_kinds: list[str] = field(default_factory=list)
    positive_signals: list[SignalHit] = field(default_factory=list)
    fp_signals: list[FalsePositiveSignal] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    disclaimer: str = RISK_SCORE_DISCLAIMER


def classify_page(
    parsed: ParsedPage,
    *,
    redirects: RedirectSummary | None = None,
    ad_report: AdAnalysisReport | None = None,
    provider_report: ProviderFingerprintReport | None = None,
    source_confidence: str | None = None,
    indonesia_only: bool = False,
) -> ClassificationResult:
    """Hitung risk score (0..100) + alasan terstruktur untuk prioritas review manusia."""
    pos_hits = evaluate_positive_signals(parsed, redirects)
    title_text = f"{parsed.title or ''} {(parsed.visible_text or '')[:1200]}".lower()
    cf_match = next((p for p in _CF_CHALLENGE_PHRASES if p in title_text), None)
    if cf_match and parsed.base_host and _DOMAIN_JUDOL_HINT_RE.search(parsed.base_host):
        pos_hits.append(
            SignalHit(
                category="waf_block",
                code="cloudflare_challenge_judol_domain",
                weight=28.0,
                description="Terhalang Cloudflare/WAF pada domain berindikator judol",
                evidence=f"{cf_match} ({parsed.base_host})",
            )
        )
    if provider_report is not None and provider_report.matches:
        for pm in provider_report.matches:
            if pm.technical_hits:
                pos_hits.append(
                    SignalHit(
                        category="provider_fingerprint",
                        code="provider_technical_asset",
                        weight=25.0,
                        description=f"Indikator teknis provider {pm.provider_name}",
                        evidence=", ".join(pm.technical_hits[:3]),
                    )
                )
            elif pm.content_hits:
                pos_hits.append(
                    SignalHit(
                        category="provider_fingerprint",
                        code="provider_content_mention",
                        weight=8.0,
                        description=f"Penyebutan game/provider {pm.provider_name}",
                        evidence=", ".join(pm.content_hits[:3]),
                    )
                )
    fp_hits = detect_false_positives(parsed, ad_report)
    hijack_hit = detect_institutional_victim(parsed)

    cat_totals: dict[str, float] = {}
    for hit in pos_hits:
        cat_totals[hit.category] = cat_totals.get(hit.category, 0.0) + hit.weight

    raw_pos = sum(min(score, _CATEGORY_CAPS.get(cat, 30.0)) for cat, score in cat_totals.items())
    raw_pos = min(100.0, round(raw_pos, 2))

    # Penalti FP terakumulasi tapi dibatasi agar tetap proporsional
    fp_penalty = min(80.0, round(sum(fp.penalty for fp in fp_hits), 2))
    risk_score = round(max(0.0, min(100.0, raw_pos - fp_penalty)), 2)

    if risk_score >= 70.0:
        priority = PriorityBand.HIGH
    elif risk_score >= 35.0:
        priority = PriorityBand.MEDIUM
    else:
        priority = PriorityBand.LOW

    fp_kinds = sorted({fp.kind.value for fp in fp_hits})
    has_operational_structure = any(h.code == "structure_operator_form" for h in pos_hits)
    likely_fp = bool(fp_hits) and (risk_score < 50.0 or not has_operational_structure)
    # Domain institusi yang disusupi konten judol kemungkinan besar KORBAN, bukan operator:
    # jangan pernah memberi label "operator diduga" pada domain seperti itu.
    hijack_victim = hijack_hit is not None
    id_target = detect_indonesia_target(parsed)
    filtered_non_id = indonesia_only and not id_target.is_indonesia_target
    suspected_operator = (
        risk_score >= 50.0 and not likely_fp and not hijack_victim and not filtered_non_id
    )

    reasons: list[str] = []
    if pos_hits:
        top_pos = sorted(pos_hits, key=lambda h: -h.weight)[:6]
        for h in top_pos:
            reasons.append(f"[+{h.weight:.0f}] {h.description} ({h.evidence})")
    else:
        reasons.append("Tidak ditemukan indikator konten atau struktur perjudian yang menonjol.")

    for fp in fp_hits:
        reasons.append(f"[-{fp.penalty:.0f} FP:{fp.kind.value}] {fp.description} ({fp.evidence})")

    if hijack_hit is not None:
        reasons.append(
            f"[!] {hijack_hit.kind.value}: {hijack_hit.description} ({hijack_hit.evidence})"
        )

    if source_confidence == ConfidenceLevel.LOW_GENERAL_THREAT_INTEL.value:
        reasons.append(
            "[info] Sumber awal adalah threat intel umum (OTX/URLhaus) dengan confidence rendah "
            "untuk judol; skor hanya didasarkan pada konten/struktur halaman."
        )

    if filtered_non_id:
        detail = ", ".join(id_target.non_indonesia_signals[:3]) or "tanpa sinyal lokal Indonesia"
        reasons.append(
            f"[filter:indonesia_only] Halaman tidak terdeteksi menyasar audiens Indonesia ({detail})."
        )

    return ClassificationResult(
        url=parsed.base_url,
        host=parsed.base_host,
        risk_score=risk_score,
        raw_positive_score=raw_pos,
        fp_penalty=fp_penalty,
        priority=priority,
        suspected_operator=suspected_operator,
        likely_false_positive=likely_fp,
        possible_hijack_victim=hijack_victim,
        is_indonesia_target=id_target.is_indonesia_target,
        filtered_non_indonesia=filtered_non_id,
        indonesia_signals=id_target.indonesia_signals,
        non_indonesia_signals=id_target.non_indonesia_signals,
        false_positive_kinds=fp_kinds,
        positive_signals=pos_hits,
        fp_signals=[*fp_hits, hijack_hit] if hijack_hit is not None else fp_hits,
        reasons=reasons,
    )
