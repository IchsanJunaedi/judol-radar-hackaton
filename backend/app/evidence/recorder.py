"""Evidence Recorder: rekam & simpan artefak evidence per kandidat ke filesystem & DB."""

import hashlib
import json
import re
import shutil
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.ads.analyzer import AdAnalysisReport
from app.auth import service as auth
from app.classify.scorer import RISK_SCORE_DISCLAIMER, ClassificationResult
from app.core.config import Settings, get_settings
from app.core.status import CandidateStatus, check_transition
from app.crawler.parser import ParsedPage
from app.crawler.redirect import RedirectSummary
from app.db.models import Candidate, CrawlRun, Evidence, User
from app.infra.asn_collector import AsnReport
from app.infra.dns_collector import DnsReport
from app.infra.rdap_collector import RdapReport
from app.infra.tls_collector import TlsReport
from app.providers.analyzer import ProviderFingerprintReport

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")
MAX_HTML_SNIPPET_CHARS = 100_000

# Ambang EVIDENCE_READY: hanya crawl yang benar-benar menghasilkan halaman yang layak
# ditinjau. Tanpa ini, target mati/timeout/SSRF-blocked tetap masuk antrean review dengan
# risk_score 0 dan halaman kosong (audit P0 #3).
_EVIDENCE_READY_STATUSES = frozenset({"ok"})


def is_reviewable_crawl(crawl_status: str) -> bool:
    """True jika hasil crawl punya konten nyata sehingga layak dipromosikan EVIDENCE_READY."""
    return (crawl_status or "").strip().lower() in _EVIDENCE_READY_STATUSES


def is_reviewable_evidence(
    crawl_status: str,
    risk_score: float | None,
    *,
    suspected_operator: bool = False,
    min_risk: float = 50.0,
    is_indonesia_target: bool = True,
    require_indonesia_target: bool = False,
) -> bool:
    """Crawl OK + sinyal cukup kuat untuk antrean manusia (bukan sekadar hostname/token CT)."""
    if not is_reviewable_crawl(crawl_status):
        return False
    if require_indonesia_target and not is_indonesia_target:
        return False
    if suspected_operator:
        return True
    return (risk_score or 0.0) >= min_risk


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _serialize_dt(obj: Any) -> Any:
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    return str(obj)


@dataclass
class EvidenceBundle:
    """Bundel lengkap evidence kandidat sesuai kebutuhan review dashboard."""

    candidate_host: str
    url: str
    final_url: str
    discovery_source: str = "unknown"
    discovery_method: str = "unknown"
    screenshot_path: str | None = None
    title: str = ""
    extracted_text: str = ""
    relevant_html: str = ""
    redirect_chain: dict[str, Any] | None = None
    dns: dict[str, Any] | None = None
    ip_info: list[dict[str, Any]] = field(default_factory=list)
    rdap: dict[str, Any] | None = None
    tls: dict[str, Any] | None = None
    ad_analysis: dict[str, Any] | None = None
    provider_fingerprints: dict[str, Any] | None = None
    risk_score: float = 0.0
    priority: str = "low"
    reasons: list[str] = field(default_factory=list)
    false_positive_kinds: list[str] = field(default_factory=list)
    suspected_operator: bool = False
    likely_false_positive: bool = False
    possible_hijack_victim: bool = False
    is_indonesia_target: bool = True
    filtered_non_indonesia: bool = False
    indonesia_signals: list[str] = field(default_factory=list)
    non_indonesia_signals: list[str] = field(default_factory=list)
    disclaimer: str = RISK_SCORE_DISCLAIMER
    recorded_at: str = field(default_factory=lambda: _utcnow().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RecordedEvidenceFiles:
    bundle_dir: str
    bundle_json_path: str
    bundle_sha256: str
    text_path: str | None = None
    text_sha256: str | None = None
    html_path: str | None = None
    html_sha256: str | None = None
    screenshot_path: str | None = None
    screenshot_sha256: str | None = None


def build_evidence_bundle(
    *,
    parsed: ParsedPage,
    classification: ClassificationResult,
    url: str | None = None,
    final_url: str | None = None,
    raw_html: str = "",
    screenshot_path: str | None = None,
    discovery_source: str = "unknown",
    discovery_method: str = "unknown",
    redirects: RedirectSummary | None = None,
    ad_report: AdAnalysisReport | None = None,
    provider_report: ProviderFingerprintReport | None = None,
    dns: DnsReport | None = None,
    asns: list[AsnReport] | None = None,
    rdap: RdapReport | None = None,
    tls: TlsReport | None = None,
) -> EvidenceBundle:
    """Rakit EvidenceBundle terstruktur dari keluaran crawler, infra, ads, dan classifier."""
    host = parsed.base_host or classification.host or "unknown"
    redir_dict = asdict(redirects) if redirects is not None else None
    ad_dict = asdict(ad_report) if ad_report is not None else None
    prov_dict = asdict(provider_report) if provider_report is not None else None
    dns_dict = asdict(dns) if dns is not None else None
    asn_list = [asdict(a) for a in (asns or [])]
    rdap_dict = asdict(rdap) if rdap is not None else None
    tls_dict = asdict(tls) if tls is not None else None

    return EvidenceBundle(
        candidate_host=host,
        url=url or parsed.base_url,
        final_url=final_url or parsed.base_url,
        discovery_source=discovery_source,
        discovery_method=discovery_method,
        screenshot_path=screenshot_path,
        title=parsed.title,
        extracted_text=parsed.visible_text,
        relevant_html=(raw_html or "")[:MAX_HTML_SNIPPET_CHARS],
        redirect_chain=redir_dict,
        dns=dns_dict,
        ip_info=asn_list,
        rdap=rdap_dict,
        tls=tls_dict,
        ad_analysis=ad_dict,
        provider_fingerprints=prov_dict,
        risk_score=classification.risk_score,
        priority=classification.priority.value,
        reasons=list(classification.reasons),
        false_positive_kinds=list(classification.false_positive_kinds),
        suspected_operator=classification.suspected_operator,
        likely_false_positive=classification.likely_false_positive,
        possible_hijack_victim=classification.possible_hijack_victim,
        is_indonesia_target=classification.is_indonesia_target,
        filtered_non_indonesia=classification.filtered_non_indonesia,
        indonesia_signals=list(classification.indonesia_signals),
        non_indonesia_signals=list(classification.non_indonesia_signals),
        disclaimer=classification.disclaimer,
    )


class EvidenceRecorder:
    """Simpan bundel evidence ke filesystem (ber-SHA-256) dan/atau tabel DB + audit state."""

    def __init__(
        self,
        *,
        evidence_dir: Path | str | None = None,
        settings: Settings | None = None,
    ) -> None:
        st = settings or get_settings()
        self._settings = st
        self._root = Path(evidence_dir or st.evidence_dir)

    def save_to_filesystem(
        self, bundle: EvidenceBundle, *, run_id: str | None = None
    ) -> RecordedEvidenceFiles:
        safe_host = _SAFE_NAME_RE.sub("_", bundle.candidate_host).strip("_")[:80] or "unknown"
        rid = run_id or _utcnow().strftime("%Y%m%dT%H%M%S_%f")
        safe_rid = _SAFE_NAME_RE.sub("_", rid).strip("_")[:64] or "run"
        bdir = self._root / safe_host / safe_rid
        bdir.mkdir(parents=True, exist_ok=True)

        # Copy screenshot ke direktori evidence bila file sumber ada
        shot_dest_str: str | None = None
        shot_sha: str | None = None
        if bundle.screenshot_path:
            src = Path(bundle.screenshot_path)
            if src.is_file():
                dest = bdir / f"screenshot{src.suffix or '.png'}"
                if src.resolve() != dest.resolve():
                    shutil.copy2(src, dest)
                shot_bytes = dest.read_bytes()
                shot_sha = _sha256_bytes(shot_bytes)
                shot_dest_str = str(dest)

        # Simpan extracted_text.txt
        text_path_str: str | None = None
        text_sha: str | None = None
        if bundle.extracted_text:
            tpath = bdir / "extracted_text.txt"
            tdata = bundle.extracted_text.encode("utf-8")
            tpath.write_bytes(tdata)
            text_path_str = str(tpath)
            text_sha = _sha256_bytes(tdata)

        # Simpan relevant.html
        html_path_str: str | None = None
        html_sha: str | None = None
        if bundle.relevant_html:
            hpath = bdir / "relevant.html"
            hdata = bundle.relevant_html.encode("utf-8")
            hpath.write_bytes(hdata)
            html_path_str = str(hpath)
            html_sha = _sha256_bytes(hdata)

        # Simpan bundle.json (tanpa menggandakan HTML mentah penuh agar ringan dibaca UI)
        payload = bundle.to_dict()
        payload["relevant_html"] = (bundle.relevant_html or "")[:4000]
        if shot_dest_str:
            payload["screenshot_path"] = shot_dest_str
        jbytes = json.dumps(payload, ensure_ascii=False, indent=2, default=_serialize_dt).encode(
            "utf-8"
        )
        jpath = bdir / "bundle.json"
        jpath.write_bytes(jbytes)

        return RecordedEvidenceFiles(
            bundle_dir=str(bdir),
            bundle_json_path=str(jpath),
            bundle_sha256=_sha256_bytes(jbytes),
            text_path=text_path_str,
            text_sha256=text_sha,
            html_path=html_path_str,
            html_sha256=html_sha,
            screenshot_path=shot_dest_str,
            screenshot_sha256=shot_sha,
        )

    def record_to_db(
        self,
        db: Session,
        candidate: Candidate,
        bundle: EvidenceBundle,
        *,
        files: RecordedEvidenceFiles | None = None,
        crawl_status: str = "ok",
        status_code: int | None = None,
        engine: str = "http",
        resolved_ip: str | None = None,
        elapsed_ms: int = 0,
        error: str | None = None,
        actor: User | None = None,
        commit: bool = True,
    ) -> tuple[CrawlRun, list[Evidence]]:
        """Catat CrawlRun + baris Evidence ke DB dan transisikan status via state machine."""
        run = CrawlRun(
            candidate_id=candidate.id,
            url=bundle.url,
            final_url=bundle.final_url,
            status_code=status_code,
            fetch_status=crawl_status,
            engine=engine,
            resolved_ip=resolved_ip,
            elapsed_ms=elapsed_ms,
            error=error,
        )
        db.add(run)
        db.flush()

        ev_rows: list[Evidence] = []

        ev_rows.append(
            Evidence(
                candidate_id=candidate.id,
                crawl_run_id=run.id,
                kind="classification",
                payload_json={
                    "risk_score": bundle.risk_score,
                    "priority": bundle.priority,
                    "reasons": bundle.reasons,
                    "false_positive_kinds": bundle.false_positive_kinds,
                    "suspected_operator": bundle.suspected_operator,
                    "likely_false_positive": bundle.likely_false_positive,
                    "possible_hijack_victim": bundle.possible_hijack_victim,
                    "is_indonesia_target": bundle.is_indonesia_target,
                    "filtered_non_indonesia": bundle.filtered_non_indonesia,
                    "indonesia_signals": bundle.indonesia_signals,
                    "non_indonesia_signals": bundle.non_indonesia_signals,
                    "disclaimer": bundle.disclaimer,
                },
            )
        )

        if files is not None:
            ev_rows.append(
                Evidence(
                    candidate_id=candidate.id,
                    crawl_run_id=run.id,
                    kind="snapshot_bundle",
                    file_path=files.bundle_json_path,
                    content_sha256=files.bundle_sha256,
                    payload_json={"title": bundle.title, "final_url": bundle.final_url},
                )
            )
            if files.screenshot_path:
                ev_rows.append(
                    Evidence(
                        candidate_id=candidate.id,
                        crawl_run_id=run.id,
                        kind="screenshot",
                        file_path=files.screenshot_path,
                        content_sha256=files.screenshot_sha256,
                    )
                )
            if files.html_path:
                ev_rows.append(
                    Evidence(
                        candidate_id=candidate.id,
                        crawl_run_id=run.id,
                        kind="html_snippet",
                        file_path=files.html_path,
                        content_sha256=files.html_sha256,
                    )
                )
            if files.text_path:
                ev_rows.append(
                    Evidence(
                        candidate_id=candidate.id,
                        crawl_run_id=run.id,
                        kind="extracted_text",
                        file_path=files.text_path,
                        content_sha256=files.text_sha256,
                    )
                )

        if any((bundle.dns, bundle.ip_info, bundle.rdap, bundle.tls)):
            ev_rows.append(
                Evidence(
                    candidate_id=candidate.id,
                    crawl_run_id=run.id,
                    kind="infra_intel",
                    payload_json=json.loads(
                        json.dumps(
                            {
                                "dns": bundle.dns,
                                "ip_info": bundle.ip_info,
                                "rdap": bundle.rdap,
                                "tls": bundle.tls,
                            },
                            default=_serialize_dt,
                        )
                    ),
                )
            )

        if bundle.ad_analysis is not None:
            ev_rows.append(
                Evidence(
                    candidate_id=candidate.id,
                    crawl_run_id=run.id,
                    kind="ad_analysis",
                    payload_json=bundle.ad_analysis,
                )
            )

        for row in ev_rows:
            db.add(row)

        candidate.risk_score = bundle.risk_score
        # Transisi legal via state machine terpusat: DISCOVERED -> ANALYZED -> EVIDENCE_READY
        cur = CandidateStatus(candidate.status)
        if cur == CandidateStatus.DISCOVERED:
            check_transition(cur, CandidateStatus.ANALYZED)
            candidate.status = CandidateStatus.ANALYZED.value
            candidate.version += 1
            auth.audit(
                db,
                actor,
                "candidate.status",
                "candidate",
                candidate.id,
                {"from": cur.value, "to": CandidateStatus.ANALYZED.value},
            )
            cur = CandidateStatus.ANALYZED

        # EVIDENCE_READY hanya untuk crawl yang menghasilkan halaman nyata. Target mati,
        # timeout, SSRF-blocked, atau ditolak robots tetap di ANALYZED dengan alasan eksplisit
        # agar tidak mengisi antrean review operator dengan halaman kosong.
        min_review_risk = self._settings.evidence_min_risk_for_review
        reviewable = is_reviewable_evidence(
            crawl_status,
            bundle.risk_score,
            suspected_operator=bundle.suspected_operator,
            min_risk=min_review_risk,
            is_indonesia_target=bundle.is_indonesia_target,
            require_indonesia_target=self._settings.filter_indonesia_only,
        )
        if cur == CandidateStatus.ANALYZED and files is not None and reviewable:
            check_transition(cur, CandidateStatus.EVIDENCE_READY)
            candidate.status = CandidateStatus.EVIDENCE_READY.value
            candidate.version += 1
            auth.audit(
                db,
                actor,
                "candidate.status",
                "candidate",
                candidate.id,
                {
                    "from": cur.value,
                    "to": CandidateStatus.EVIDENCE_READY.value,
                    "risk_score": bundle.risk_score,
                },
            )

        if commit:
            db.commit()
        return run, ev_rows
