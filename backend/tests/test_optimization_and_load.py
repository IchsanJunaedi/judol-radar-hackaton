"""Tests Phase 8: worker concurrency, retry reliability, auth rate-limit, monitoring, E2E, load."""

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient

from app.ads.analyzer import analyze_passive_ads
from app.auth.deps import current_user
from app.classify import PriorityBand, classify_page
from app.core.monitoring import AuthRateLimiter, get_auth_rate_limiter, get_runtime_monitor
from app.core.normalize import normalize
from app.crawler.frontier import CrawlFrontier
from app.crawler.http_crawler import CrawlFetchStatus, HttpCrawler
from app.crawler.parser import parse_html
from app.db.models import Role
from app.db.session import get_db
from app.evidence import EvidenceRecorder
from app.main import create_app
from app.workers import (
    InMemoryQueueBackend,
    PermanentJobError,
    RetryableJobError,
    RetryPolicy,
    WorkerPool,
    run_analysis_pipeline,
)


def test_retry_policy_exponential_cap_and_jitter():
    policy = RetryPolicy(base_delay_seconds=30, max_delay_seconds=300, jitter_ratio=0.1)
    rng = random.Random(42)
    d1 = policy.compute_delay(1, rng=rng)
    d2 = policy.compute_delay(2, rng=rng)
    d10 = policy.compute_delay(10, rng=rng)
    assert 27 <= d1 <= 33
    assert 54 <= d2 <= 66
    assert 270 <= d10 <= 300  # tidak melebihi max_delay_seconds


def test_worker_pool_concurrency_and_retry_reliability():
    """8 worker paralel menguras 200 job (normal, retryable sementara, & permanent error)."""
    backend = InMemoryQueueBackend()
    pool = WorkerPool(backend, retry_policy=RetryPolicy(base_delay_seconds=0))

    lock = threading.Lock()
    attempts_by_job: dict[int, int] = {}
    completed_ids: list[int] = []

    def handler(payload: dict) -> None:
        jid = payload["idx"]
        kind = payload["mode"]
        with lock:
            attempts_by_job[jid] = attempts_by_job.get(jid, 0) + 1
            attempt_no = attempts_by_job[jid]

        if kind == "permanent":
            raise PermanentJobError("invalid payload")
        if kind == "flaky" and attempt_no == 1:
            raise RetryableJobError("temporary 503")

        with lock:
            completed_ids.append(jid)

    pool.register("analyze", handler)

    for i in range(170):
        backend.enqueue("analyze", {"idx": i, "mode": "ok"})
    for i in range(170, 190):
        backend.enqueue("analyze", {"idx": i, "mode": "flaky"})
    for i in range(190, 200):
        backend.enqueue("analyze", {"idx": i, "mode": "permanent"})

    stats = pool.run_until_empty(concurrency=8, poll_sleep_seconds=0.005, max_idle_polls=4)
    counts = backend.counts()

    assert counts["done"] == 190
    assert counts["failed"] == 10
    assert counts["queued"] == 0 and counts["running"] == 0
    assert len(completed_ids) == 190 and len(set(completed_ids)) == 190  # tidak ada eksekusi ganda
    assert stats["succeeded"] == 190
    assert stats["retried"] == 20
    assert stats["failed_permanent"] == 10
    assert stats["processed"] == 220


def test_auth_rate_limiter_lockout_and_fastapi_429(monkeypatch):
    t = [1000.0]
    lim = AuthRateLimiter(
        max_failures=3, window_seconds=60.0, lockout_seconds=120.0, clock=lambda: t[0]
    )
    assert lim.check_allowed("1.2.3.4") == (True, 0.0)
    assert lim.record_failure("1.2.3.4") == 0.0
    assert lim.record_failure("1.2.3.4") == 0.0
    assert lim.record_failure("1.2.3.4") == 120.0

    allowed, retry = lim.check_allowed("1.2.3.4")
    assert allowed is False and retry > 100.0

    # Setelah lockout berakhir -> diizinkan lagi
    t[0] += 121.0
    assert lim.check_allowed("1.2.3.4")[0] is True

    # Uji melalui FastAPI middleware/dependency (401 x3 -> 429)
    from app.auth import deps as auth_deps
    from app.auth import service as auth_service

    global_lim = get_auth_rate_limiter()
    global_lim.reset()
    test_lim = AuthRateLimiter(max_failures=3, window_seconds=60.0, lockout_seconds=60.0)
    monkeypatch.setattr(auth_deps, "get_auth_rate_limiter", lambda: test_lim)
    monkeypatch.setattr(auth_service, "authenticate", lambda db, tok: None)

    app = create_app()
    app.dependency_overrides[get_db] = lambda: SimpleNamespace()
    client = TestClient(app)

    for _ in range(3):
        r = client.get("/api/users/me", headers={"Authorization": "Bearer jr_wrong"})
        assert r.status_code == 401
    r4 = client.get("/api/users/me", headers={"Authorization": "Bearer jr_wrong"})
    assert r4.status_code == 429
    assert "Retry-After" in r4.headers


def test_runtime_monitoring_middleware_and_admin_endpoint(monkeypatch):
    from app.queue import jobs as pg_jobs

    monitor = get_runtime_monitor()
    monitor.reset()
    monkeypatch.setattr(
        pg_jobs, "stats", lambda db: {"queued": 1, "running": 0, "done": 5, "failed": 0}
    )

    active_user = SimpleNamespace(id=1, name="admin1", role=Role.ADMIN.value, is_active=True)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: SimpleNamespace()
    app.dependency_overrides[current_user] = lambda: active_user
    client = TestClient(app)

    assert client.get("/dashboard").status_code == 200
    assert client.get("/api/does-not-exist").status_code == 404

    res = client.get("/api/monitoring/runtime")
    assert res.status_code == 200
    body = res.json()
    assert body["runtime"]["total_requests"] >= 2
    assert body["runtime"]["errors_4xx"] >= 1
    assert body["jobs"]["done"] == 5

    # Reviewer tidak boleh mengakses runtime monitoring admin
    active_user.role = Role.REVIEWER.value
    assert client.get("/api/monitoring/runtime").status_code == 403


def test_end_to_end_analysis_pipeline_crawl_to_evidence(tmp_path: Path):
    html = """<!doctype html>
    <html>
      <head><title>Slot Gacor Maxwin — Deposit Pulsa &amp; QRIS</title></head>
      <body>
        <h1>Situs Slot Gacor Pragmatic Play &amp; Togel</h1>
        <p>Deposit pulsa tanpa potongan, bonus new member 100%, withdraw cepat.</p>
        <a href="/daftar">Daftar</a><a href="/login">Login</a><a href="/deposit">Deposit</a>
        <form action="/register" method="post">
          <input name="username" /><input type="password" name="password" />
          <input name="bank" /><input name="no_rek" />
        </form>
      </body>
    </html>"""

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    pub_res = lambda h, p: ["93.184.216.34"]  # noqa: E731
    dns_map = {
        ("slot-e2e.example.xyz", "A"): ["93.184.216.34"],
        ("example.xyz", "NS"): ["ns1.private-ops.net"],
    }
    cymru = {
        "34.216.184.93.origin.asn.cymru.com": ["64512 | 93.184.216.0/24 | ID | apnic | 2025-01-01"],
        "AS64512.asn.cymru.com": ["64512 | ID | apnic | 2025-01-01 | PRIVATE-HOST, ID"],
    }

    def fake_tls(ip, port, sni, timeout):
        return ({"subjectAltName": (("DNS", "slot-e2e.example.xyz"),)}, b"der-bytes-e2e")

    recorder = EvidenceRecorder(evidence_dir=tmp_path / "evidence")
    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        crawler = HttpCrawler(client=http_client, resolver=pub_res)
        out = run_analysis_pipeline(
            "https://slot-e2e.example.xyz/",
            http_crawler=crawler,
            dns_query_fn=lambda d, t: dns_map.get((d, t), []),
            asn_query_fn=lambda q: cymru.get(q, []),
            tls_fetch_fn=fake_tls,
            resolver=pub_res,
            evidence_recorder=recorder,
            discovery_source="crtsh",
            discovery_method="ct_log",
        )

    assert out.fetch.fetch_status == CrawlFetchStatus.OK
    assert out.classification.priority == PriorityBand.HIGH
    assert out.classification.risk_score >= 70.0
    assert len(out.infra_edges) >= 4
    assert out.files is not None and Path(out.files.bundle_json_path).is_file()


def test_load_parallel_parse_classify_and_frontier_throughput():
    """Load test ringan: 400 halaman diproses paralel oleh 8 thread tanpa race/error."""
    sample_html = (
        "<html><head><title>Slot Gacor 88</title></head>"
        "<body><p>Daftar slot gacor deposit pulsa bonus new member.</p>"
        "<a href='/daftar'>Daftar</a><a href='/login'>Login</a><a href='/deposit'>Deposit</a>"
        "</body></html>"
    )

    def _work(idx: int) -> float:
        url = f"https://kandidat-{idx}.example.xyz/promo"
        norm = normalize(url)
        page = parse_html(sample_html, norm.url)
        ads = analyze_passive_ads(page)
        res = classify_page(page, ad_report=ads)
        return res.risk_score

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as ex:
        scores = list(ex.map(_work, range(400)))
    elapsed = time.monotonic() - started

    assert len(scores) == 400
    assert all(s > 0 for s in scores)
    assert elapsed < 10.0

    # Frontier stress: 500 URL (150 unik + 350 duplikat) diproses cepat & akurat
    frontier = CrawlFrontier(max_depth=2, max_pages=300, max_pages_per_host=5)
    for i in range(500):
        frontier.add(f"https://host-{i % 50}.example.org/p/{i % 3}", depth=i % 2)
    stats = frontier.stats()
    assert stats["enqueued_total"] == 150
    assert stats["skipped_duplicates"] == 350
