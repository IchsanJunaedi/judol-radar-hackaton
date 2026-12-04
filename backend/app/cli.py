"""CLI:
- python -m app.cli create-admin <name>   (token ditampilkan sekali)
- python -m app.cli run-worker [concurrency]
"""

import sys
import threading

from app.auth.service import AuthError, create_user
from app.core.config import get_settings
from app.crawler.playwright_engine import PlaywrightEngine
from app.db.models import Candidate, Role
from app.db.session import get_session_factory
from app.discovery import DISCOVERY_JOB, DiscoveryRunner, get_default_registry
from app.evidence import EvidenceRecorder
from app.infra.graph import persist_edges
from app.intake.service import ANALYZE_JOB
from app.providers.registry import PROVIDER_REGISTRY
from app.queue import jobs as queue_jobs
from app.workers import (
    PermanentJobError,
    PostgresQueueBackend,
    WorkerPool,
    enqueue_crawl_leads,
    enqueue_infra_leads,
    enqueue_mirror_variants,
    maybe_auto_approve_candidate,
    run_analysis_pipeline,
)


def handle_discovery(payload: dict) -> None:
    query = payload.get("query")
    limit = payload.get("limit")
    raw_sources = payload.get("sources")
    sources: list[str] | None
    if isinstance(raw_sources, list):
        sources = [str(x) for x in raw_sources]
    else:
        sources = None
    factory = get_session_factory()
    with factory() as db:
        runner = DiscoveryRunner(get_default_registry())
        if sources:
            for name in sources:
                eff_query = query if isinstance(query, str) else None
                if (
                    name == "twitter_x"
                    and eff_query
                    and eff_query.lower().startswith("site:")
                    and not eff_query.lower().startswith(("site:x.com", "site:twitter.com"))
                ):
                    eff_query = None
                runner.run_source(
                    db,
                    name,
                    query=eff_query,
                    limit=limit if isinstance(limit, int) else None,
                )
        else:
            runner.run_all_configured(
                db,
                query=query if isinstance(query, str) else None,
                limit=limit if isinstance(limit, int) else None,
            )


_AUTO_CONTEXT_DEV_QUERIES = (
    '"link gacor" "daftar" "slot"',
    '"link cuan" "slot" "maxwin"',
    '"rtp live" "slot gacor hari ini"',
    '"bandar togel terpercaya" "4d"',
    '"situs slot88" "login" "daftar"',
    '"depo 10k" "slot gacor" "bonus new member"',
    '"link alternatif" "slot gacor" "rtp"',
    'site:x.com "link gacor" OR "link cuan"',
    'site:x.com "slot gacor" "daftar"',
    'site:facebook.com "slot gacor"',
    'site:facebook.com "link gacor" "daftar"',
    'site:t.me "link alternatif" "togel"',
    'site:tiktok.com "link gacor" "slot"',
    'site:.co.id "slot gacor"',
)


def _start_discovery_scheduler(factory, stop: threading.Event) -> threading.Thread | None:
    st = get_settings()
    if st.discovery_auto_interval_seconds <= 0:
        return None
    sources = [s.strip() for s in st.discovery_auto_sources.split(",") if s.strip()]
    providers = [p.display_name for p in PROVIDER_REGISTRY]

    def _loop() -> None:
        idx = 0
        while not stop.wait(st.discovery_auto_interval_seconds):
            payload: dict[str, object] = {"sources": sources or None, "limit": 20}
            if providers and (not sources or "provider_discovery" in sources):
                payload["query"] = providers[idx % len(providers)]
                idx += 1
            elif "context_dev" in sources:
                payload["query"] = _AUTO_CONTEXT_DEV_QUERIES[idx % len(_AUTO_CONTEXT_DEV_QUERIES)]
                idx += 1
            with factory() as db:
                queue_jobs.enqueue(
                    db,
                    DISCOVERY_JOB,
                    payload,
                    dedup_key="discovery:auto",
                )
                db.commit()

    t = threading.Thread(target=_loop, name="discovery-scheduler", daemon=True)
    t.start()
    return t


def _run_worker_cmd(concurrency: int) -> int:
    factory = get_session_factory()
    st = get_settings()
    recorder = EvidenceRecorder(settings=st)
    pool = WorkerPool(PostgresQueueBackend(factory))
    # Engine dibuat sekali per proses worker agar semaphore batas halaman & cache tetap berlaku.
    playwright_engine = (
        PlaywrightEngine(settings=st) if st.playwright_render_mode.lower() != "never" else None
    )

    def handle_analyze(payload: dict) -> None:
        cid = payload.get("candidate_id")
        if not isinstance(cid, int):
            raise PermanentJobError("missing integer candidate_id")
        raw_depth = payload.get("depth", 0)
        depth = raw_depth if isinstance(raw_depth, int) and raw_depth >= 0 else 0
        with factory() as db:
            cand = db.get(Candidate, cid)
            if cand is None:
                raise PermanentJobError(f"candidate {cid} not found")
            out = run_analysis_pipeline(
                cand.first_url,
                playwright_engine=playwright_engine,
                evidence_recorder=recorder,
                settings=st,
            )
            persist_edges(db, out.infra_edges, commit=False)
            enqueue_crawl_leads(db, cand, out, current_depth=depth, settings=st, commit=False)
            enqueue_infra_leads(db, cand, out, current_depth=depth, settings=st, commit=False)
            enqueue_mirror_variants(db, cand, out, current_depth=depth, settings=st, commit=False)
            recorder.record_to_db(
                db,
                cand,
                out.bundle,
                files=out.files,
                crawl_status=out.fetch.fetch_status.value,
                status_code=out.fetch.status_code,
                engine=out.engine,
                resolved_ip=out.fetch.resolved_ip,
                elapsed_ms=out.fetch.elapsed_ms,
                error=out.fetch.error,
                commit=False,
            )
            maybe_auto_approve_candidate(db, cand, out, settings=st, commit=False)
            db.commit()

    pool.register(ANALYZE_JOB, handle_analyze)
    pool.register(DISCOVERY_JOB, handle_discovery)
    stop = threading.Event()
    _start_discovery_scheduler(factory, stop)
    print(f"Starting JUDOL RADAR worker pool (concurrency={concurrency})...")
    try:
        pool.run_forever(
            stop_event=stop,
            concurrency=concurrency,
            poll_interval_seconds=get_settings().worker_poll_interval_seconds,
        )
    except KeyboardInterrupt:
        print("Worker pool stopped.")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "create-admin":
        with get_session_factory()() as db:
            try:
                user, token = create_user(db, argv[1], Role.ADMIN)
            except AuthError as e:
                print(f"error: {e}")
                return 1
        print(
            f"Admin '{user.name}' created. Simpan token ini, tidak akan ditampilkan lagi:\n{token}"
        )
        return 0

    if len(argv) in (1, 2) and argv[0] == "enqueue-discovery":
        limit = int(argv[1]) if len(argv) == 2 else get_settings().discovery_default_limit
        with get_session_factory()() as db:
            job = queue_jobs.enqueue(
                db, DISCOVERY_JOB, {"limit": limit}, dedup_key="discovery:manual"
            )
            db.commit()
        if job is None:
            print("Discovery job already queued.")
        else:
            print(f"Enqueued discovery job #{job.id} (limit={limit}).")
        return 0

    if len(argv) in (1, 2) and argv[0] == "run-worker":
        conc = int(argv[1]) if len(argv) == 2 else get_settings().worker_concurrency
        return _run_worker_cmd(max(1, conc))

    print(
        "usage:\n"
        "  python -m app.cli create-admin <name>\n"
        "  python -m app.cli run-worker [N]\n"
        "  python -m app.cli enqueue-discovery [limit]"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
