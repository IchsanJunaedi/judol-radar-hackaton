"""Concurrent WorkerPool, RetryPolicy, dead-letter reliability, dan E2E analysis pipeline."""

import random
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.ads.analyzer import AdAnalysisReport, analyze_passive_ads
from app.classify import ClassificationResult, classify_page
from app.core.config import Settings, get_settings
from app.crawler.http_crawler import CrawlFetchResult, CrawlFetchStatus, HttpCrawler
from app.crawler.parser import ParsedPage, parse_html
from app.crawler.playwright_engine import BrowserRenderResult, PlaywrightEngine
from app.crawler.redirect import RedirectSummary, analyze_redirects
from app.crawler.safe_fetch import RedirectHop, ResolverFn
from app.db.models import Job, JobStatus, utcnow
from app.evidence import (
    EvidenceBundle,
    EvidenceRecorder,
    RecordedEvidenceFiles,
    build_evidence_bundle,
)
from app.infra.asn_collector import AsnReport, TxtQueryFn, collect_asn
from app.infra.dns_collector import DnsQueryFn, DnsReport, collect_dns
from app.infra.graph import InfraEdgeRecord, InfraProfile, edges_from_profile
from app.infra.rdap_collector import RdapReport, collect_rdap
from app.infra.tls_collector import TlsFetchFn, TlsReport, collect_tls
from app.providers import ProviderFingerprintReport, analyze_provider_fingerprints
from app.queue import jobs as pg_jobs
from app.workers.subpages import maybe_crawl_operational_subpages


class RetryableJobError(Exception):
    """Error sementara yang aman untuk di-retry dengan exponential backoff."""


class PermanentJobError(Exception):
    """Error permanen yang langsung gagal tanpa mengulang retry."""


@dataclass(frozen=True)
class RetryPolicy:
    base_delay_seconds: int = 30
    max_delay_seconds: int = 3600
    jitter_ratio: float = 0.1

    def compute_delay(self, attempt: int, *, rng: random.Random | None = None) -> int:
        if self.base_delay_seconds <= 0:
            return 0
        raw = min(self.max_delay_seconds, self.base_delay_seconds * (2 ** max(0, attempt - 1)))
        if self.jitter_ratio <= 0 or raw <= 1:
            return max(1, int(raw))
        gen = rng or random
        span = raw * self.jitter_ratio
        jittered = raw + gen.uniform(-span, span)
        return max(1, min(self.max_delay_seconds, int(round(jittered))))


class JobLike(Protocol):
    id: int
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int


class QueueBackend(Protocol):
    def claim(self, worker_id: str, kinds: list[str] | None = None) -> JobLike | None: ...
    def complete(self, job_id: int, worker_id: str) -> bool: ...
    def fail(
        self,
        job_id: int,
        worker_id: str,
        error: str,
        *,
        retry_delay_seconds: int,
        permanent: bool = False,
    ) -> bool: ...


class PostgresQueueBackend:
    """Backend antrean produksi berbasis PostgreSQL FOR UPDATE SKIP LOCKED."""

    def __init__(self, session_factory) -> None:
        self._factory = session_factory

    def claim(self, worker_id: str, kinds: list[str] | None = None) -> JobLike | None:
        with self._factory() as db:
            job = pg_jobs.claim_next(db, worker_id, kinds=kinds)
            if job is None:
                return None
            db.expunge(job)
            return job

    def complete(self, job_id: int, worker_id: str) -> bool:
        with self._factory() as db:
            return pg_jobs.complete(db, job_id, worker_id)

    def fail(
        self,
        job_id: int,
        worker_id: str,
        error: str,
        *,
        retry_delay_seconds: int,
        permanent: bool = False,
    ) -> bool:
        with self._factory() as db:
            if permanent:
                job = db.get(Job, job_id, with_for_update=True)
                if job is None or job.locked_by != worker_id:
                    db.rollback()
                    return False
                job.status = JobStatus.FAILED.value
                job.last_error = error[: pg_jobs.MAX_ERROR_LEN]
                job.finished_at = utcnow()
                job.locked_by = job.locked_until = None
                db.commit()
                return True
            return pg_jobs.fail(
                db, job_id, worker_id, error, retry_delay_seconds=retry_delay_seconds
            )


@dataclass
class _MemJob:
    id: int
    kind: str
    payload: dict[str, Any]
    status: str = JobStatus.QUEUED.value
    attempts: int = 0
    max_attempts: int = 3
    run_after: float = 0.0
    locked_by: str | None = None
    last_error: str | None = None


class InMemoryQueueBackend:
    """Backend antrean thread-safe in-memory untuk pengujian konkurensi & load test."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._next_id = 1
        self._jobs: dict[int, _MemJob] = {}

    def enqueue(
        self, kind: str, payload: dict[str, Any] | None = None, *, max_attempts: int = 3
    ) -> _MemJob:
        with self._lock:
            j = _MemJob(
                id=self._next_id,
                kind=kind,
                payload=dict(payload or {}),
                max_attempts=max_attempts,
                run_after=0.0,
            )
            self._jobs[j.id] = j
            self._next_id += 1
            return j

    def claim(self, worker_id: str, kinds: list[str] | None = None) -> JobLike | None:
        now = self._clock()
        with self._lock:
            for j in self._jobs.values():
                if j.status != JobStatus.QUEUED.value or j.run_after > now:
                    continue
                if kinds and j.kind not in kinds:
                    continue
                j.status = JobStatus.RUNNING.value
                j.attempts += 1
                j.locked_by = worker_id
                return j
            return None

    def complete(self, job_id: int, worker_id: str) -> bool:
        with self._lock:
            j = self._jobs.get(job_id)
            if j is None or j.status != JobStatus.RUNNING.value or j.locked_by != worker_id:
                return False
            j.status = JobStatus.DONE.value
            j.locked_by = None
            return True

    def fail(
        self,
        job_id: int,
        worker_id: str,
        error: str,
        *,
        retry_delay_seconds: int,
        permanent: bool = False,
    ) -> bool:
        now = self._clock()
        with self._lock:
            j = self._jobs.get(job_id)
            if j is None or j.status != JobStatus.RUNNING.value or j.locked_by != worker_id:
                return False
            j.last_error = error
            j.locked_by = None
            if permanent or j.attempts >= j.max_attempts:
                j.status = JobStatus.FAILED.value
            else:
                j.status = JobStatus.QUEUED.value
                j.run_after = now + max(0.0, retry_delay_seconds)
            return True

    def counts(self) -> dict[str, int]:
        with self._lock:
            out = {s.value: 0 for s in JobStatus}
            for j in self._jobs.values():
                out[j.status] = out.get(j.status, 0) + 1
            return out


class WorkerStats:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.processed = 0
        self.succeeded = 0
        self.retried = 0
        self.failed_permanent = 0
        self.active_workers = 0
        self._latencies_ms: deque[float] = deque(maxlen=2000)
        self.errors_by_kind: dict[str, int] = {}

    def record(self, kind: str, outcome: str, elapsed_ms: float) -> None:
        with self._lock:
            self.processed += 1
            self._latencies_ms.append(elapsed_ms)
            if outcome == "ok":
                self.succeeded += 1
            elif outcome == "retry":
                self.retried += 1
                self.errors_by_kind[kind] = self.errors_by_kind.get(kind, 0) + 1
            else:
                self.failed_permanent += 1
                self.errors_by_kind[kind] = self.errors_by_kind.get(kind, 0) + 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            avg_ms = (
                round(sum(self._latencies_ms) / len(self._latencies_ms), 2)
                if self._latencies_ms
                else 0.0
            )
            return {
                "processed": self.processed,
                "succeeded": self.succeeded,
                "retried": self.retried,
                "failed_permanent": self.failed_permanent,
                "active_workers": self.active_workers,
                "avg_latency_ms": avg_ms,
                "errors_by_kind": dict(self.errors_by_kind),
            }


JobHandler = Callable[[dict[str, Any]], None]


class WorkerPool:
    """Pool worker multi-thread dengan retry policy, klasifikasi error permanen vs sementara."""

    def __init__(
        self,
        backend: QueueBackend,
        *,
        retry_policy: RetryPolicy | None = None,
    ) -> None:
        self._backend = backend
        self._policy = retry_policy or RetryPolicy()
        self._handlers: dict[str, JobHandler] = {}
        self.stats = WorkerStats()

    def register(self, kind: str, handler: JobHandler) -> None:
        self._handlers[kind] = handler

    def run_once(self, worker_id: str) -> bool:
        kinds = list(self._handlers.keys()) or None
        job = self._backend.claim(worker_id, kinds=kinds)
        if job is None:
            return False

        started = time.monotonic()
        handler = self._handlers.get(job.kind)
        if handler is None:
            self._backend.fail(
                job.id,
                worker_id,
                f"no handler registered for kind={job.kind}",
                retry_delay_seconds=0,
                permanent=True,
            )
            self.stats.record(job.kind, "fail", (time.monotonic() - started) * 1000)
            return True

        try:
            handler(job.payload)
        except PermanentJobError as e:
            self._backend.fail(job.id, worker_id, str(e), retry_delay_seconds=0, permanent=True)
            self.stats.record(job.kind, "fail", (time.monotonic() - started) * 1000)
            return True
        except Exception as e:
            will_retry = job.attempts < job.max_attempts
            delay = self._policy.compute_delay(job.attempts)
            self._backend.fail(
                job.id,
                worker_id,
                f"{type(e).__name__}: {e}",
                retry_delay_seconds=delay,
                permanent=False,
            )
            self.stats.record(
                job.kind,
                "retry" if will_retry else "fail",
                (time.monotonic() - started) * 1000,
            )
            return True

        self._backend.complete(job.id, worker_id)
        self.stats.record(job.kind, "ok", (time.monotonic() - started) * 1000)
        return True

    def run_until_empty(
        self,
        *,
        concurrency: int = 2,
        poll_sleep_seconds: float = 0.01,
        max_idle_polls: int = 3,
    ) -> dict[str, Any]:
        """Jalankan N worker paralel hingga seluruh antrean (termasuk retry siap) kosong."""
        workers = max(1, concurrency)

        def _loop(idx: int) -> None:
            wid = f"worker-{idx}"
            idle = 0
            while idle < max_idle_polls:
                did_work = self.run_once(wid)
                if did_work:
                    idle = 0
                else:
                    idle += 1
                    if idle < max_idle_polls and poll_sleep_seconds > 0:
                        time.sleep(poll_sleep_seconds)

        threads = [threading.Thread(target=_loop, args=(i + 1,)) for i in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return self.stats.snapshot()

    def run_forever(
        self,
        *,
        concurrency: int = 2,
        poll_interval_seconds: float = 0.5,
        stop_event: threading.Event | None = None,
    ) -> None:
        stop = stop_event or threading.Event()
        workers = max(1, concurrency)

        def _loop(idx: int) -> None:
            wid = f"worker-{idx}"
            while not stop.is_set():
                if not self.run_once(wid):
                    stop.wait(poll_interval_seconds)

        threads = [
            threading.Thread(target=_loop, args=(i + 1,), daemon=True) for i in range(workers)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()


@dataclass
class AnalysisPipelineOutput:
    fetch: CrawlFetchResult
    parsed: ParsedPage
    redirects: RedirectSummary
    ads: AdAnalysisReport
    dns: DnsReport
    asns: list[AsnReport]
    tls: TlsReport
    infra_edges: list[InfraEdgeRecord]
    classification: ClassificationResult
    bundle: EvidenceBundle
    rdap: RdapReport | None = None
    providers: ProviderFingerprintReport | None = None
    files: RecordedEvidenceFiles | None = None
    render: BrowserRenderResult | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def engine(self) -> str:
        return "playwright" if self.render is not None else "http"


def browser_render_to_fetch_result(render: BrowserRenderResult) -> CrawlFetchResult:
    """Padamkan hasil render Playwright ke bentuk CrawlFetchResult agar hilir pipeline seragam."""
    hops: list[RedirectHop] = []
    if render.final_url != render.url:
        hops.append(
            RedirectHop(
                url=render.url,
                status_code=render.status_code or 0,
                location=render.final_url,
                resolved_ip="",
            )
        )
    return CrawlFetchResult(
        url=render.url,
        final_url=render.final_url,
        status_code=render.status_code,
        fetch_status=render.fetch_status,
        redirect_chain=hops,
        resolved_ip=None,
        attempts=1,
        elapsed_ms=render.elapsed_ms,
        error=render.error,
        fetched_at=render.rendered_at,
    )


_JS_SHELL_MAX_VISIBLE_CHARS = 400


def _looks_like_js_shell(fetch: CrawlFetchResult, parsed: ParsedPage) -> bool:
    """Deteksi halaman yang isinya dibangun JavaScript (markup ada, teks terlihat nyaris kosong).

    Situs judol sering menyembunyikan konten sampai JS jalan; halaman seperti ini perlu render.
    """
    if fetch.fetch_status != CrawlFetchStatus.OK or not fetch.body:
        return False
    if "<script" not in fetch.text.lower():
        return False
    return len(parsed.visible_text.strip()) < _JS_SHELL_MAX_VISIBLE_CHARS


def _should_render(
    fetch: CrawlFetchResult,
    parsed: ParsedPage,
    render_decision: str,
    *,
    has_playwright: bool,
) -> bool:
    """Keputusan apakah perlu render browser: always / never / auto.

    Kepatuhan wajib: bila robots.txt melarang atau SSRF guard menolak, JANGAN render — render
    bukan jalan pintas untuk melewati robots.txt atau akses internal.
    """
    if not has_playwright:
        return False
    if fetch.fetch_status in {
        CrawlFetchStatus.ROBOTS_DISALLOWED,
        CrawlFetchStatus.SSRF_BLOCKED,
    }:
        return False
    if render_decision == "never":
        return False
    if render_decision == "always":
        return True
    if render_decision != "auto":
        return False
    # auto: render bila HTTP gagal (non-OK yang bisa dipulihkan) atau halaman bergantung JS.
    return fetch.fetch_status in {
        CrawlFetchStatus.HTTP_ERROR,
        CrawlFetchStatus.TOO_LARGE,
        CrawlFetchStatus.NETWORK_ERROR,
    } or _looks_like_js_shell(fetch, parsed)


def run_analysis_pipeline(
    url: str,
    *,
    http_crawler: HttpCrawler | None = None,
    playwright_engine: PlaywrightEngine | None = None,
    render_mode: str | None = None,
    dns_query_fn: DnsQueryFn | None = None,
    asn_query_fn: TxtQueryFn | None = None,
    tls_fetch_fn: TlsFetchFn | None = None,
    rdap_fn: Callable[..., RdapReport] | None = None,
    resolver: ResolverFn | None = None,
    evidence_recorder: EvidenceRecorder | None = None,
    discovery_source: str = "unknown",
    discovery_method: str = "unknown",
    source_confidence: str | None = None,
    settings: Settings | None = None,
) -> AnalysisPipelineOutput:
    """Pipeline E2E: Crawl (HTTP, opsional render Playwright + screenshot) -> Parse -> Passive Ads
    -> Infra -> Classify -> Evidence."""
    st = settings or get_settings()
    crawler = http_crawler or HttpCrawler(settings=st, resolver=resolver)
    fetch = crawler.fetch(url)

    notes: list[str] = []
    render: BrowserRenderResult | None = None
    html_text = fetch.text if fetch.fetch_status == CrawlFetchStatus.OK else ""
    parsed = parse_html(html_text, fetch.final_url)

    subpage = maybe_crawl_operational_subpages(
        landing_fetch=fetch,
        landing_parsed=parsed,
        crawler=crawler,
        settings=st,
    )
    if subpage is not None:
        fetch = subpage.fetch
        html_text = fetch.text if fetch.fetch_status == CrawlFetchStatus.OK else ""
        parsed = subpage.parsed
        notes.append(
            "menggunakan halaman operasional dalam host: " + ", ".join(subpage.extra_urls[:3])
        )

    mode = (render_mode or st.playwright_render_mode).lower()
    if _should_render(fetch, parsed, mode, has_playwright=playwright_engine is not None):
        assert playwright_engine is not None
        render = playwright_engine.render(
            fetch.final_url or url,
            take_screenshot=st.playwright_screenshot_enabled,
        )
        if render.fetch_status == CrawlFetchStatus.OK and render.html:
            # Render sukses: DOM hasil browser (lebih kaya untuk SPA/anti-JS) jadi sumber parse.
            fetch = browser_render_to_fetch_result(render)
            fetch.body = render.html.encode("utf-8", errors="replace")
            fetch.body_size = len(fetch.body)
            html_text = fetch.text
            parsed = parse_html(html_text, fetch.final_url)
        else:
            reason = render.error or "no html"
            notes.append(f"render {render.fetch_status.value}: {reason}; memakai respons HTTP")
            render = None

    redirects = analyze_redirects(
        fetch.url,
        fetch.final_url,
        fetch.redirect_chain,
        meta_refresh_url=parsed.meta_refresh_url,
        js_redirect_urls=parsed.js_redirect_urls,
    )
    ads = analyze_passive_ads(parsed, redirects)

    dns_rep = collect_dns(fetch.final_url, query_fn=dns_query_fn, settings=st)
    asn_reps = [
        collect_asn(ip, txt_query_fn=asn_query_fn, settings=st) for ip in dns_rep.public_ips[:3]
    ]
    tls_rep = collect_tls(
        fetch.final_url, resolver=resolver, tls_fetch_fn=tls_fetch_fn, settings=st
    )
    profile = InfraProfile(
        host=parsed.base_host or fetch.final_url,
        dns=dns_rep,
        asns=asn_reps,
        tls=tls_rep,
        redirect_targets=[h.location for h in fetch.redirect_chain],
    )
    edges = edges_from_profile(profile)

    providers = analyze_provider_fingerprints(parsed, raw_html=html_text, ad_report=ads)
    cls = classify_page(
        parsed,
        redirects=redirects,
        ad_report=ads,
        provider_report=providers,
        source_confidence=source_confidence,
        indonesia_only=st.filter_indonesia_only,
    )
    rdap_rep: RdapReport | None = None
    if rdap_fn is not None:
        rdap_rep = rdap_fn(fetch.final_url, settings=st, resolver=resolver)
    elif cls.risk_score >= st.infra_rdap_min_risk_score and resolver is None:
        rdap_rep = collect_rdap(fetch.final_url, settings=st)

    bundle = build_evidence_bundle(
        parsed=parsed,
        classification=cls,
        url=fetch.url,
        final_url=fetch.final_url,
        raw_html=html_text,
        screenshot_path=render.screenshot_path if render is not None else None,
        discovery_source=discovery_source,
        discovery_method=discovery_method,
        redirects=redirects,
        ad_report=ads,
        provider_report=providers,
        dns=dns_rep,
        asns=asn_reps,
        rdap=rdap_rep,
        tls=tls_rep,
    )
    files = evidence_recorder.save_to_filesystem(bundle) if evidence_recorder is not None else None
    return AnalysisPipelineOutput(
        fetch=fetch,
        parsed=parsed,
        redirects=redirects,
        ads=ads,
        dns=dns_rep,
        asns=asn_reps,
        tls=tls_rep,
        infra_edges=edges,
        classification=cls,
        bundle=bundle,
        rdap=rdap_rep,
        providers=providers,
        files=files,
        render=render,
        notes=notes,
    )
