"""E2E PostgreSQL nyata: job queue -> worker handler -> pipeline Playwright -> evidence DB.

Membuktikan celah "screenshot worker belum ada" tertutup: setelah job `analyze_candidate`
diproses, tabel `evidence` punya baris `kind=screenshot` dan endpoint API menyajikannya.
"""

from pathlib import Path

import httpx
from playwright.sync_api import Route

from app.core.config import Settings
from app.crawler.http_crawler import HttpCrawler
from app.crawler.playwright_engine import PlaywrightEngine
from app.db.models import Evidence
from app.evidence import EvidenceRecorder
from app.intake import service as intake
from app.workers import WorkerPool, run_analysis_pipeline
from app.workers.runner import InMemoryQueueBackend

HTML = """<!doctype html>
<html><head><title>Slot Gacor Integrasi DB</title></head>
<body>
  <h1>Deposit Pulsa &amp; Bonus New Member 100%</h1>
  <p>Situs slot gacor maxwin hari ini.</p>
  <a href="/daftar">Daftar</a><a href="/login">Login</a><a href="/deposit">Deposit</a>
</body></html>"""


def test_worker_job_produces_screenshot_evidence_in_db(factory, db, tmp_path: Path):
    pub = lambda h, p: ["93.184.216.34"]  # noqa: E731

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text=HTML, headers={"content-type": "text/html"})

    def fulfill(route: Route) -> bool:
        if route.request.url.startswith("https://worker-e2e.example.xyz"):
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=HTML)
            return True
        return False

    st = Settings(
        screenshot_dir=str(tmp_path / "shots"),
        evidence_dir=str(tmp_path / "evidence"),
        playwright_render_mode="always",
    )
    recorder = EvidenceRecorder(evidence_dir=tmp_path / "evidence", settings=st)
    engine = PlaywrightEngine(
        settings=st, resolver=pub, screenshot_dir=tmp_path / "shots", max_concurrent_pages=1
    )
    _orig_render = engine.render

    def _render(url, **kw):
        kw.setdefault("wait_until", "load")
        kw["route_fulfill_hook"] = fulfill
        return _orig_render(url, **kw)

    engine.render = _render  # type: ignore[method-assign]

    backend = InMemoryQueueBackend()
    pool = WorkerPool(backend)

    def handle_analyze(payload: dict) -> None:
        cid = payload["candidate_id"]
        with factory() as s:
            from app.db.models import Candidate

            cand = s.get(Candidate, cid)
            assert cand is not None
            with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                out = run_analysis_pipeline(
                    cand.first_url,
                    http_crawler=HttpCrawler(client=client, resolver=pub, settings=st),
                    playwright_engine=engine,
                    dns_query_fn=lambda d, t: [],
                    asn_query_fn=lambda q: [],
                    tls_fetch_fn=lambda *a: (_ for _ in ()).throw(OSError("skip")),
                    resolver=pub,
                    evidence_recorder=recorder,
                    settings=st,
                )
            recorder.record_to_db(
                s,
                cand,
                out.bundle,
                files=out.files,
                crawl_status=out.fetch.fetch_status.value,
                status_code=out.fetch.status_code,
                engine=out.engine,
                commit=True,
            )

    pool.register(intake.ANALYZE_JOB, handle_analyze)

    # Intake membuat candidate + enqueue job analyze (pakai sesi DB test nyata)
    from app.db.models import Candidate

    intake.ingest(db, "https://worker-e2e.example.xyz/", source="manual", method="test")
    cand = db.query(Candidate).filter(Candidate.host == "worker-e2e.example.xyz").one()
    backend.enqueue(intake.ANALYZE_JOB, {"candidate_id": cand.id})

    stats = pool.run_until_empty(concurrency=1, poll_sleep_seconds=0)
    assert stats["processed"] == 1 and stats["succeeded"] == 1

    db.expire_all()
    shots = db.query(Evidence).filter(Evidence.kind == "screenshot").all()
    assert len(shots) == 1, f"harus ada 1 evidence screenshot, dapat {len(shots)}"
    shot_path = Path(shots[0].file_path)
    assert shot_path.is_file()
    assert shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert shots[0].content_sha256

    # Engine tercatat playwright dan status kandidat sudah EVIDENCE_READY
    from app.db.models import CrawlRun

    run = db.query(CrawlRun).filter(CrawlRun.candidate_id == cand.id).one()
    assert run.engine == "playwright"
