"""CLI:
- python -m app.cli create-admin <name>   (token ditampilkan sekali)
- python -m app.cli run-worker [concurrency]
"""

import sys

from app.auth.service import AuthError, create_user
from app.core.config import get_settings
from app.crawler.playwright_engine import PlaywrightEngine
from app.db.models import Candidate, Role
from app.db.session import get_session_factory
from app.evidence import EvidenceRecorder
from app.infra.graph import persist_edges
from app.intake.service import ANALYZE_JOB
from app.workers import (
    PermanentJobError,
    PostgresQueueBackend,
    WorkerPool,
    enqueue_crawl_leads,
    enqueue_infra_leads,
    run_analysis_pipeline,
)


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
                commit=True,
            )

    pool.register(ANALYZE_JOB, handle_analyze)
    print(f"Starting JUDOL RADAR worker pool (concurrency={concurrency})...")
    try:
        pool.run_forever(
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

    if len(argv) in (1, 2) and argv[0] == "run-worker":
        conc = int(argv[1]) if len(argv) == 2 else get_settings().worker_concurrency
        return _run_worker_cmd(max(1, conc))

    print("usage:\n  python -m app.cli create-admin <name>\n  python -m app.cli run-worker [N]")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
