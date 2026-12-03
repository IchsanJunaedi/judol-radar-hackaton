from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import service as auth
from app.auth.deps import current_user, require_roles
from app.core.config import Settings, get_settings
from app.core.monitoring import get_runtime_monitor
from app.core.normalize import InvalidTarget
from app.core.status import SUBMITTER_VISIBLE, CandidateStatus
from app.db.models import (
    AuditLog,
    Candidate,
    CrawlRun,
    Job,
    JobStatus,
    Observation,
    Review,
    Role,
    SubmissionBatch,
    SubmissionItem,
    User,
)
from app.db.session import get_db
from app.discovery import (
    DISCOVERY_JOB,
    DiscoveryRunner,
    ReportParseError,
    SourceRegistry,
    build_community_records,
    get_default_registry,
    ingest_records,
    parse_public_report,
)
from app.intake import service as intake
from app.providers.registry import PROVIDER_REGISTRY
from app.queue import jobs
from app.review import service as review_svc
from app.submission import service as sub_svc
from app.link_cards.service import (
    LinkBoardUsageError,
    build_link_board,
    bulk_set_link_board_used,
    clear_link_board_used,
    parse_group_filter,
    set_link_board_used,
)

router = APIRouter()


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(select(1))
    return {"status": "ok"}


# ---------- users (admin) ----------
class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    role: Role


class UserOut(BaseModel):
    id: int
    name: str
    role: str
    is_active: bool
    token_prefix: str
    created_at: datetime
    last_used_at: datetime | None

    model_config = {"from_attributes": True}


class UserWithToken(UserOut):
    token: str  # ditampilkan sekali saja


admin_only = require_roles()


@router.get("/users/me", response_model=UserOut)
def me(user: User = Depends(current_user)) -> User:
    return user


@router.post("/users", response_model=UserWithToken, status_code=201)
def create_user(
    body: UserCreate, db: Session = Depends(get_db), actor: User = Depends(admin_only)
) -> dict:
    try:
        user, token = auth.create_user(db, body.name, body.role, actor)
    except auth.AuthError as e:
        raise HTTPException(409, str(e)) from e
    return {**UserOut.model_validate(user).model_dump(), "token": token}


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(admin_only)) -> list[User]:
    return list(db.scalars(select(User).order_by(User.id)))


def _get_user(db: Session, user_id: int) -> User:
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "user not found")
    return u


@router.post("/users/{user_id}/revoke", response_model=UserOut)
def revoke(user_id: int, db: Session = Depends(get_db), actor: User = Depends(admin_only)) -> User:
    u = _get_user(db, user_id)
    try:
        auth.revoke_user(db, u, actor)
    except auth.AuthError as e:
        raise HTTPException(409, str(e)) from e
    return u


@router.post("/users/{user_id}/rotate-token", response_model=UserWithToken)
def rotate(user_id: int, db: Session = Depends(get_db), actor: User = Depends(admin_only)) -> dict:
    u = _get_user(db, user_id)
    try:
        token = auth.rotate_token(db, u, actor)
    except auth.AuthError as e:
        raise HTTPException(409, str(e)) from e
    return {**UserOut.model_validate(u).model_dump(), "token": token}


# ---------- candidates ----------
class IntakeIn(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    source: str = Field(default="manual", max_length=64)
    raw_ref: str | None = Field(default=None, max_length=2048)


class CandidateOut(BaseModel):
    id: int
    host: str
    registrable_domain: str
    status: str
    risk_score: float | None
    version: int = 1
    needs_investigation: bool = False
    locked_by_user_id: int | None = None
    locked_until: datetime | None = None
    decision_source: str | None = None
    rejection_reason: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class IntakeOut(BaseModel):
    created: bool
    candidate: CandidateOut


intake_roles = require_roles(Role.REVIEWER)
view_roles = require_roles(Role.REVIEWER, Role.SUBMITTER)


@router.post("/candidates", response_model=IntakeOut)
def intake_one(
    body: IntakeIn, db: Session = Depends(get_db), actor: User = Depends(intake_roles)
) -> dict:
    try:
        r = intake.ingest(
            db, body.url, source=body.source, method="manual_api", raw_ref=body.raw_ref, actor=actor
        )
    except InvalidTarget as e:
        raise HTTPException(422, f"invalid target: {e}") from e
    return {"created": r.created, "candidate": r.candidate}


@router.post("/candidates/import-csv")
async def import_csv(
    file: UploadFile = File(...), db: Session = Depends(get_db), actor: User = Depends(intake_roles)
) -> dict:
    data = await file.read(intake.get_settings().csv_max_bytes + 1)
    try:
        items = intake.parse_csv_targets(data)
    except intake.CsvError as e:
        raise HTTPException(422, str(e)) from e
    summary = intake.ingest_many(
        db, items, source="csv_import", method="csv", raw_ref=file.filename, actor=actor
    )
    auth.audit(
        db,
        actor,
        "intake.csv",
        "candidate",
        None,
        {"file": file.filename, "total": summary.total, "created": summary.created},
    )
    db.commit()
    return summary.__dict__


@router.get("/candidates", response_model=list[CandidateOut])
def list_candidates(
    status: str | None = None,
    needs_investigation: bool | None = None,
    search: str | None = None,
    sort: str = "newest",
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
    user: User = Depends(view_roles),
) -> list:
    limit = max(1, min(limit, 500))
    if sort == "risk_desc":
        order = (Candidate.risk_score.desc().nullslast(), Candidate.id.desc())
    elif sort == "risk_asc":
        order = (Candidate.risk_score.asc().nullslast(), Candidate.id.desc())
    elif sort == "oldest":
        order = (Candidate.id.asc(),)
    else:
        order = (Candidate.id.desc(),)

    stmt = select(Candidate).order_by(*order).limit(limit).offset(max(0, offset))
    if user.role == Role.SUBMITTER.value:
        stmt = stmt.where(Candidate.status.in_([s.value for s in SUBMITTER_VISIBLE]))
    if status:
        stmt = stmt.where(Candidate.status == status.upper())
    if needs_investigation is not None:
        stmt = stmt.where(Candidate.needs_investigation.is_(needs_investigation))
    if search and search.strip():
        stmt = stmt.where(Candidate.host.ilike(f"%{search.strip()}%"))
    return list(db.scalars(stmt))


@router.get("/candidates/{cid}", response_model=CandidateOut)
def get_candidate(
    cid: int, db: Session = Depends(get_db), user: User = Depends(view_roles)
) -> Candidate:
    c = db.get(Candidate, cid)
    if c is None or (
        user.role == Role.SUBMITTER.value and c.status not in {s.value for s in SUBMITTER_VISIBLE}
    ):
        raise HTTPException(404, "candidate not found")
    return c


@router.get("/stats")
def stats(db: Session = Depends(get_db), _: User = Depends(require_roles(Role.REVIEWER))) -> dict:
    rows = db.execute(select(Candidate.status, func.count()).group_by(Candidate.status)).all()
    return {
        "candidates_by_status": {s: n for s, n in rows},
        "total_candidates": sum(n for _, n in rows),
    }


@router.get("/jobs/stats")
def job_stats(db: Session = Depends(get_db), _: User = Depends(admin_only)) -> dict:
    return jobs.stats(db)


# ---------- discovery & community submission ----------
def get_discovery_registry() -> SourceRegistry:
    return get_default_registry()


class DiscoveryRunIn(BaseModel):
    source: str = Field(min_length=1, max_length=64)
    query: str | None = Field(default=None, max_length=256)
    limit: int | None = Field(default=None, ge=1, le=500)


class CommunitySubmitIn(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=100)
    reporter: str | None = Field(default=None, max_length=80)
    reference_url: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=300)


@router.get("/discovery/sources")
def list_discovery_sources(
    registry: SourceRegistry = Depends(get_discovery_registry),
    _: User = Depends(intake_roles),
) -> list[dict]:
    return registry.all_statuses()


_TOKEN_BALANCE_CACHE: dict[str, tuple[float, int | None]] = {}


def _get_api_token_balances(db: Session, st: Settings) -> dict[str, int | None]:
    import time

    import httpx

    ctx_credits: int | None = None
    latest_ctx_logs = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.action == "discovery.run", AuditLog.entity_id == "context_dev")
            .order_by(AuditLog.id.desc())
            .limit(10)
        )
    )
    for row in latest_ctx_logs:
        rem = (row.detail or {}).get("quota_remaining")
        if isinstance(rem, int):
            ctx_credits = rem
            break

    tw_credits: int | None = None
    tw_key = st.twitterapi_io_key.get_secret_value().strip()
    if tw_key:
        now_m = time.monotonic()
        cached = _TOKEN_BALANCE_CACHE.get("twitter_x")
        if cached and now_m - cached[0] < 60.0:
            tw_credits = cached[1]
        else:
            try:
                resp = httpx.get(
                    "https://api.twitterapi.io/oapi/my/info",
                    headers={"X-API-Key": tw_key},
                    timeout=3.0,
                )
                if resp.status_code == 200:
                    val = resp.json().get("recharge_credits")
                    if isinstance(val, int):
                        tw_credits = val
            except Exception:
                tw_credits = cached[1] if cached else None
            _TOKEN_BALANCE_CACHE["twitter_x"] = (now_m, tw_credits)

    return {
        "context_dev_credits": ctx_credits,
        "twitter_x_credits": tw_credits,
    }


@router.get("/discovery/live-status")
def discovery_live_status(
    db: Session = Depends(get_db),
    _: User = Depends(intake_roles),
) -> dict:
    st = get_settings()
    active_jobs = list(
        db.scalars(
            select(Job)
            .where(
                Job.kind == DISCOVERY_JOB,
                Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
            )
            .order_by(Job.id.desc())
            .limit(5)
        )
    )
    recent_audits = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.action == "discovery.run")
            .order_by(AuditLog.id.desc())
            .limit(12)
        )
    )
    evidence_ready = (
        db.scalar(
            select(func.count())
            .select_from(Candidate)
            .where(Candidate.status == CandidateStatus.EVIDENCE_READY.value)
        )
        or 0
    )
    running_crawl_jobs = list(
        db.scalars(
            select(Job)
            .where(Job.kind == intake.ANALYZE_JOB, Job.status == JobStatus.RUNNING.value)
            .order_by(Job.id.desc())
            .limit(5)
        )
    )
    active_cids = [
        j.payload.get("candidate_id")
        for j in running_crawl_jobs
        if isinstance(j.payload, dict) and isinstance(j.payload.get("candidate_id"), int)
    ]
    cand_map = (
        {c.id: c for c in db.scalars(select(Candidate).where(Candidate.id.in_(active_cids)))}
        if active_cids
        else {}
    )
    active_crawls = [
        {
            "job_id": j.id,
            "candidate_id": cid,
            "host": cand_map[cid].host if cid in cand_map else f"candidate#{cid}",
            "url": cand_map[cid].first_url if cid in cand_map else "",
            "worker": j.locked_by,
        }
        for j in running_crawl_jobs
        for cid in [j.payload.get("candidate_id") if isinstance(j.payload, dict) else None]
    ]
    recent_crawl_rows = db.execute(
        select(CrawlRun, Candidate)
        .join(Candidate, Candidate.id == CrawlRun.candidate_id)
        .order_by(CrawlRun.id.desc())
        .limit(8)
    ).all()
    provider_names = [p.display_name for p in PROVIDER_REGISTRY]
    last_q = next(
        ((a.detail or {}).get("query") for a in recent_audits if (a.detail or {}).get("query")),
        None,
    )
    if last_q in provider_names:
        next_provider = provider_names[(provider_names.index(last_q) + 1) % len(provider_names)]
    else:
        next_provider = provider_names[0] if provider_names else None

    return {
        "auto_interval_seconds": st.discovery_auto_interval_seconds,
        "auto_sources": [s.strip() for s in st.discovery_auto_sources.split(",") if s.strip()],
        "rotation_providers": provider_names,
        "next_provider": next_provider,
        "active_discovery_jobs": [
            {
                "id": j.id,
                "status": j.status,
                "payload": j.payload,
                "created_at": j.created_at.isoformat(),
            }
            for j in active_jobs
        ],
        "active_crawls": active_crawls,
        "recent_crawls": [
            {
                "id": cr.id,
                "candidate_id": c.id,
                "host": c.host,
                "url": cr.final_url or cr.url,
                "status_code": cr.status_code,
                "fetch_status": cr.fetch_status,
                "engine": cr.engine,
                "elapsed_ms": cr.elapsed_ms,
                "risk_score": c.risk_score,
                "candidate_status": c.status,
                "created_at": cr.created_at.isoformat(),
            }
            for cr, c in recent_crawl_rows
        ],
        "job_queue": jobs.stats(db),
        "evidence_ready_count": evidence_ready,
        "token_balances": _get_api_token_balances(db, st),
        "recent_runs": [
            {
                "id": a.id,
                "ts": a.ts.isoformat(),
                "source": a.entity_id,
                **(a.detail or {}),
            }
            for a in recent_audits
        ],
    }


@router.get("/discovery/twitter-results")
def list_twitter_results(
    limit: int = 200,
    db: Session = Depends(get_db),
    _: User = Depends(intake_roles),
) -> dict:
    """Daftar link & akun X hasil source `twitter_x` (kandidat tetap masuk alur /review)."""
    import re

    capped = max(1, min(limit, 500))
    rows = db.execute(
        select(Observation, Candidate)
        .join(Candidate, Candidate.id == Observation.candidate_id)
        .where(Observation.source == "twitter_x")
        .order_by(Observation.id.desc())
        .limit(capped)
    ).all()

    uname_re = re.compile(r"https?://(?:x|twitter)\.com/([^/]+)/status/", re.IGNORECASE)
    items: list[dict] = []
    accounts: set[str] = set()
    evidence_ready = 0
    seen_cids: set[int] = set()

    for obs, cand in rows:
        m = uname_re.search(obs.raw_ref or "")
        username = m.group(1) if m else "-"
        if username != "-":
            accounts.add(username.lower())
        if cand.id not in seen_cids:
            seen_cids.add(cand.id)
            if cand.status == CandidateStatus.EVIDENCE_READY.value:
                evidence_ready += 1
        items.append(
            {
                "observation_id": obs.id,
                "candidate_id": cand.id,
                "host": cand.host,
                "first_url": cand.first_url,
                "status": cand.status,
                "risk_score": cand.risk_score,
                "username": username,
                "tweet_url": obs.raw_ref,
                "was_duplicate": obs.was_duplicate,
                "observed_at": obs.observed_at.isoformat(),
            }
        )

    return {
        "total_links": len(items),
        "unique_candidates": len(seen_cids),
        "total_accounts": len(accounts),
        "evidence_ready_count": evidence_ready,
        "items": items,
    }


@router.post("/discovery/run")
def run_discovery_source(
    body: DiscoveryRunIn,
    db: Session = Depends(get_db),
    registry: SourceRegistry = Depends(get_discovery_registry),
    actor: User = Depends(intake_roles),
) -> dict:
    try:
        registry.get(body.source)
    except KeyError as e:
        raise HTTPException(404, f"unknown discovery source: {body.source}") from e
    runner = DiscoveryRunner(registry)
    report = runner.run_source(db, body.source, query=body.query, limit=body.limit, actor=actor)
    return report.__dict__


@router.post("/discovery/enqueue", status_code=202)
def enqueue_discovery_source(
    body: DiscoveryRunIn,
    db: Session = Depends(get_db),
    registry: SourceRegistry = Depends(get_discovery_registry),
    actor: User = Depends(intake_roles),
) -> dict:
    """Antrekan discovery ke background worker agar tidak kena proxy timeout di UI."""
    try:
        registry.get(body.source)
    except KeyError as e:
        raise HTTPException(404, f"unknown discovery source: {body.source}") from e
    payload: dict[str, object] = {"sources": [body.source]}
    if body.query:
        payload["query"] = body.query
    if body.limit:
        payload["limit"] = body.limit
    job = jobs.enqueue(
        db,
        DISCOVERY_JOB,
        payload,
        dedup_key=f"discovery:manual:{body.source}",
        priority=5,
    )
    auth.audit(db, actor, "discovery.enqueue", "discovery_source", body.source, payload)
    db.commit()
    return {
        "queued": job is not None,
        "job_id": job.id if job else None,
        "source": body.source,
    }


@router.post("/discovery/import-report")
async def import_public_report(
    file: UploadFile = File(...),
    source_label: str = Form(default="public_report"),
    raw_ref: str | None = Form(default=None),
    fmt: str = Form(default="auto"),
    db: Session = Depends(get_db),
    actor: User = Depends(intake_roles),
) -> dict:
    data = await file.read(intake.get_settings().csv_max_bytes + 1)
    try:
        records = parse_public_report(
            data,
            source=source_label,
            filename=file.filename,
            default_raw_ref=raw_ref,
            fmt=fmt,
        )
    except ReportParseError as e:
        raise HTTPException(422, str(e)) from e
    summary = ingest_records(db, records, actor=actor, commit=False)
    auth.audit(
        db,
        actor,
        "discovery.import_report",
        "candidate",
        None,
        {
            "file": file.filename,
            "source_label": source_label,
            "total": summary.total,
            "created": summary.created,
            "duplicates": summary.duplicates,
            "invalid": summary.invalid,
        },
    )
    db.commit()
    return summary.__dict__


@router.post("/community/submit")
def submit_community(
    body: CommunitySubmitIn,
    db: Session = Depends(get_db),
    actor: User = Depends(intake_roles),
) -> dict:
    records = build_community_records(
        body.urls,
        reporter=body.reporter,
        reference_url=body.reference_url,
        notes=body.notes,
    )
    summary = ingest_records(db, records, actor=actor, commit=False)
    auth.audit(
        db,
        actor,
        "discovery.community_submit",
        "candidate",
        None,
        {
            "reporter": body.reporter,
            "total": summary.total,
            "created": summary.created,
            "duplicates": summary.duplicates,
            "invalid": summary.invalid,
        },
    )
    db.commit()
    return summary.__dict__


# ---------- human verification & evidence viewer (Phase 6) ----------
class LockIn(BaseModel):
    force_admin: bool = False


class ReviewActionIn(BaseModel):
    decision: review_svc.ReviewDecision
    reason: str | None = Field(default=None, max_length=2000)
    notes: str | None = Field(default=None, max_length=2000)
    expected_version: int | None = Field(default=None, ge=1)


def _get_candidate_or_404(db: Session, cid: int) -> Candidate:
    c = db.get(Candidate, cid)
    if c is None:
        raise HTTPException(404, "candidate not found")
    return c


@router.get("/candidates/{cid}/detail")
def candidate_detail(
    cid: int,
    db: Session = Depends(get_db),
    _: User = Depends(intake_roles),
) -> dict:
    c = _get_candidate_or_404(db, cid)
    return review_svc.build_candidate_detail(db, c)


@router.get("/candidates/{cid}/screenshot")
def candidate_screenshot(
    cid: int,
    db: Session = Depends(get_db),
    _: User = Depends(intake_roles),
) -> FileResponse:
    _get_candidate_or_404(db, cid)
    path = review_svc.get_latest_screenshot_path(db, cid)
    if path is None:
        raise HTTPException(404, "screenshot not found")
    return FileResponse(path, media_type="image/png")


@router.get("/candidates/{cid}/reviews")
def candidate_reviews(
    cid: int,
    db: Session = Depends(get_db),
    _: User = Depends(intake_roles),
) -> list[dict]:
    _get_candidate_or_404(db, cid)
    rows = db.execute(
        select(Review, User.name)
        .join(User, User.id == Review.reviewer_user_id)
        .where(Review.candidate_id == cid)
        .order_by(Review.created_at.desc())
    ).all()
    return [
        {
            "id": rev.id,
            "reviewer_user_id": rev.reviewer_user_id,
            "reviewer_name": uname,
            "decision": rev.decision,
            "decision_source": rev.decision_source,
            "from_status": rev.from_status,
            "to_status": rev.to_status,
            "reason": rev.reason,
            "notes": rev.notes,
            "created_at": rev.created_at.isoformat(),
        }
        for rev, uname in rows
    ]


@router.post("/candidates/{cid}/lock", response_model=CandidateOut)
def lock_candidate(
    cid: int,
    body: LockIn | None = None,
    db: Session = Depends(get_db),
    actor: User = Depends(intake_roles),
) -> Candidate:
    c = _get_candidate_or_404(db, cid)
    try:
        return review_svc.acquire_lock(db, c, actor, force_admin=bool(body and body.force_admin))
    except review_svc.ReviewLockError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/candidates/{cid}/unlock", response_model=CandidateOut)
def unlock_candidate(
    cid: int,
    db: Session = Depends(get_db),
    actor: User = Depends(intake_roles),
) -> Candidate:
    c = _get_candidate_or_404(db, cid)
    try:
        return review_svc.release_lock(db, c, actor)
    except review_svc.ReviewLockError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/candidates/{cid}/review")
def review_candidate(
    cid: int,
    body: ReviewActionIn,
    db: Session = Depends(get_db),
    actor: User = Depends(intake_roles),
) -> dict:
    c = _get_candidate_or_404(db, cid)
    try:
        rev = review_svc.submit_review(
            db,
            c,
            actor,
            decision=body.decision,
            reason=body.reason,
            notes=body.notes,
            expected_version=body.expected_version,
        )
    except (review_svc.ReviewLockError, review_svc.ReviewConflictError) as e:
        raise HTTPException(409, str(e)) from e
    except review_svc.ReviewValidationError as e:
        raise HTTPException(422, str(e)) from e
    return {
        "review_id": rev.id,
        "candidate_id": c.id,
        "decision": rev.decision,
        "decision_source": rev.decision_source,
        "from_status": rev.from_status,
        "to_status": rev.to_status,
        "reason": rev.reason,
        "notes": rev.notes,
        "candidate_version": c.version,
        "needs_investigation": c.needs_investigation,
    }


class StatusChangeIn(BaseModel):
    status: CandidateStatus
    reason: str | None = Field(default=None, max_length=2000)
    expected_version: int | None = None


@router.post("/candidates/{cid}/status", response_model=CandidateOut)
def change_candidate_status_endpoint(
    cid: int,
    body: StatusChangeIn,
    db: Session = Depends(get_db),
    actor: User = Depends(intake_roles),
) -> Candidate:
    c = _get_candidate_or_404(db, cid)
    try:
        return review_svc.change_candidate_status(
            db,
            c,
            actor,
            target_status=body.status,
            reason=body.reason,
            expected_version=body.expected_version,
        )
    except (review_svc.ReviewLockError, review_svc.ReviewConflictError) as e:
        raise HTTPException(409, str(e)) from e
    except review_svc.ReviewValidationError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/metrics")
def dashboard_metrics(
    db: Session = Depends(get_db),
    _: User = Depends(intake_roles),
) -> dict:
    return review_svc.compute_metrics(db)


@router.get("/audit")
def audit_logs(
    action: str | None = None,
    entity_type: str | None = None,
    limit: int = 100,
    db: Session = Depends(get_db),
    _: User = Depends(intake_roles),
) -> list[dict]:
    return review_svc.list_audit_logs(db, action=action, entity_type=entity_type, limit=limit)





# ---------- link board (kartu salin URL) ----------
link_board_roles = require_roles(Role.REVIEWER, Role.SUBMITTER)


@router.get("/link-board")
def get_link_board(
    groups: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(link_board_roles),
) -> dict:
    """Kartu link siap salin, dikelompokkan per status (20 URL/kartu dari konfigurasi)."""
    parsed = parse_group_filter(groups)
    submitter_view = user.role == Role.SUBMITTER.value
    return build_link_board(db, groups=parsed, submitter_view=submitter_view)



class LinkBoardUsageIn(BaseModel):
    candidate_id: int = Field(ge=1)
    used: bool


@router.put("/link-board/usage")
def put_link_board_usage(
    body: LinkBoardUsageIn,
    db: Session = Depends(get_db),
    actor: User = Depends(link_board_roles),
) -> dict:
    cand = db.get(Candidate, body.candidate_id)
    if cand is None:
        raise HTTPException(404, "candidate not found")
    submitter_view = actor.role == Role.SUBMITTER.value
    try:
        set_link_board_used(
            db, cand, actor, used=body.used, submitter_view=submitter_view
        )
    except LinkBoardUsageError as e:
        raise HTTPException(403, str(e)) from e
    auth.audit(
        db,
        actor,
        "link_board.used" if body.used else "link_board.unused",
        "candidate",
        str(body.candidate_id),
        {"candidate_id": body.candidate_id, "used": body.used},
    )
    db.commit()
    return {"candidate_id": body.candidate_id, "used": body.used}


class LinkBoardBulkUsageIn(BaseModel):
    candidate_ids: list[int] = Field(min_length=1)
    used: bool


@router.put("/link-board/usage/bulk")
def put_link_board_usage_bulk(
    body: LinkBoardBulkUsageIn,
    db: Session = Depends(get_db),
    actor: User = Depends(link_board_roles),
) -> dict:
    submitter_view = actor.role == Role.SUBMITTER.value
    try:
        updated = bulk_set_link_board_used(
            db,
            body.candidate_ids,
            actor,
            used=body.used,
            submitter_view=submitter_view,
        )
    except LinkBoardUsageError as e:
        status = 404 if "not found" in str(e).lower() else 422
        raise HTTPException(status, str(e)) from e
    auth.audit(
        db,
        actor,
        "link_board.bulk_used" if body.used else "link_board.bulk_unused",
        "link_board",
        None,
        {"count": updated, "used": body.used},
    )
    db.commit()
    return {"updated": updated, "used": body.used}


@router.post("/link-board/usage/reset")
def reset_link_board_usage(
    db: Session = Depends(get_db),
    actor: User = Depends(link_board_roles),
) -> dict:
    cleared = clear_link_board_used(db)
    auth.audit(
        db,
        actor,
        "link_board.reset_used",
        "link_board",
        None,
        {"cleared": cleared},
    )
    db.commit()
    return {"cleared": cleared}


# ---------- submission manager & konfirmasi panitia (Phase 7) ----------
submitter_roles = require_roles(Role.SUBMITTER)


class BatchCreateIn(BaseModel):
    candidate_ids: list[int] | None = None
    batch_size: int | None = Field(default=None, ge=1)
    export_format: sub_svc.ExportFormat = sub_svc.ExportFormat.CSV
    notes: str | None = Field(default=None, max_length=2000)


class BatchPendingIn(BaseModel):
    committee_ref: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=2000)


class CommitteeConfirmIn(BaseModel):
    outcome: sub_svc.CommitteeOutcome
    evidence_note: str = Field(min_length=3, max_length=2000)
    committee_ref: str | None = Field(default=None, max_length=255)


def _serialize_batch(b: SubmissionBatch) -> dict:
    return {
        "id": b.id,
        "created_by_user_id": b.created_by_user_id,
        "status": b.status,
        "export_format": b.export_format,
        "item_count": b.item_count,
        "max_batch_size_used": b.max_batch_size_used,
        "batch_interval_seconds_used": b.batch_interval_seconds_used,
        "config_unverified_notice": b.config_unverified_notice,
        "notes": b.notes,
        "exported_at": b.exported_at.isoformat() if b.exported_at else None,
        "submitted_at": b.submitted_at.isoformat() if b.submitted_at else None,
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }


def _serialize_item(it: SubmissionItem) -> dict:
    return {
        "id": it.id,
        "batch_id": it.batch_id,
        "candidate_id": it.candidate_id,
        "host": it.host_snapshot,
        "url": it.url_snapshot,
        "item_status": it.item_status,
        "committee_ref": it.committee_ref,
        "committee_notes": it.committee_notes,
        "confirmed_by_user_id": it.confirmed_by_user_id,
        "confirmed_at": it.confirmed_at.isoformat() if it.confirmed_at else None,
    }


@router.get("/submissions/queue")
def submission_queue(
    limit: int = 100,
    db: Session = Depends(get_db),
    _: User = Depends(submitter_roles),
) -> dict:
    cands = sub_svc.list_submission_queue(db, limit=limit)
    return {
        "config": sub_svc.submission_config_info(),
        "count": len(cands),
        "candidates": [CandidateOut.model_validate(c).model_dump() for c in cands],
    }


@router.post("/submissions/batches", status_code=201)
def create_batch(
    body: BatchCreateIn,
    db: Session = Depends(get_db),
    actor: User = Depends(submitter_roles),
) -> dict:
    try:
        batch, items = sub_svc.create_submission_batch(
            db,
            actor,
            candidate_ids=body.candidate_ids,
            batch_size=body.batch_size,
            export_format=body.export_format,
            notes=body.notes,
        )
    except sub_svc.SubmissionCooldownError as e:
        raise HTTPException(
            429, str(e), headers={"Retry-After": str(int(e.retry_after_seconds) + 1)}
        ) from e
    except sub_svc.SubmissionDuplicateError as e:
        raise HTTPException(409, str(e)) from e
    except sub_svc.SubmissionPermissionError as e:
        raise HTTPException(403, str(e)) from e
    except sub_svc.SubmissionValidationError as e:
        raise HTTPException(422, str(e)) from e
    return {
        "batch": _serialize_batch(batch),
        "items": [_serialize_item(it) for it in items],
    }


@router.get("/submissions/batches")
def list_batches(
    limit: int = 50,
    db: Session = Depends(get_db),
    _: User = Depends(submitter_roles),
) -> list[dict]:
    capped = max(1, min(limit, 200))
    rows = list(
        db.scalars(select(SubmissionBatch).order_by(SubmissionBatch.id.desc()).limit(capped))
    )
    return [_serialize_batch(b) for b in rows]


@router.get("/submissions/batches/{batch_id}")
def get_batch_detail(
    batch_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(submitter_roles),
) -> dict:
    batch = db.get(SubmissionBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "submission batch not found")
    items = list(
        db.scalars(
            select(SubmissionItem)
            .where(SubmissionItem.batch_id == batch_id)
            .order_by(SubmissionItem.id.asc())
        )
    )
    return {"batch": _serialize_batch(batch), "items": [_serialize_item(it) for it in items]}


@router.get("/submissions/batches/{batch_id}/export")
def export_batch(
    batch_id: int,
    fmt: sub_svc.ExportFormat | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(submitter_roles),
) -> PlainTextResponse:
    batch = db.get(SubmissionBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "submission batch not found")
    items = list(
        db.scalars(
            select(SubmissionItem)
            .where(SubmissionItem.batch_id == batch_id)
            .order_by(SubmissionItem.id.asc())
        )
    )
    content, media_type, filename = sub_svc.render_batch_export(batch, items, fmt=fmt)
    return PlainTextResponse(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/submissions/batches/{batch_id}/pending")
def mark_batch_as_pending(
    batch_id: int,
    body: BatchPendingIn | None = None,
    db: Session = Depends(get_db),
    actor: User = Depends(submitter_roles),
) -> dict:
    batch = db.get(SubmissionBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "submission batch not found")
    items = list(db.scalars(select(SubmissionItem).where(SubmissionItem.batch_id == batch_id)))
    cids = [it.candidate_id for it in items]
    cands = (
        {c.id: c for c in db.scalars(select(Candidate).where(Candidate.id.in_(cids)))}
        if cids
        else {}
    )
    updated = sub_svc.mark_batch_pending(
        db,
        batch,
        items,
        cands,
        actor,
        committee_ref=body.committee_ref if body else None,
        notes=body.notes if body else None,
    )
    return {"batch_id": batch.id, "updated_items": updated, "batch_status": batch.status}


@router.post("/submissions/items/{item_id}/confirm")
def confirm_committee_outcome(
    item_id: int,
    body: CommitteeConfirmIn,
    db: Session = Depends(get_db),
    actor: User = Depends(submitter_roles),
) -> dict:
    item = db.get(SubmissionItem, item_id)
    if item is None:
        raise HTTPException(404, "submission item not found")
    cand = db.get(Candidate, item.candidate_id)
    if cand is None:
        raise HTTPException(404, "candidate not found")
    try:
        updated = sub_svc.record_committee_confirmation(
            db,
            cand,
            item,
            actor,
            outcome=body.outcome,
            evidence_note=body.evidence_note,
            committee_ref=body.committee_ref,
        )
    except sub_svc.SubmissionPermissionError as e:
        raise HTTPException(403, str(e)) from e
    except sub_svc.SubmissionValidationError as e:
        raise HTTPException(422, str(e)) from e
    return {
        "item": _serialize_item(updated),
        "candidate_status": cand.status,
        "decision_source": cand.decision_source,
        "candidate_version": cand.version,
    }


# ---------- monitoring & dead-letter replay (Phase 8) ----------
@router.get("/monitoring/runtime")
def monitoring_runtime(
    db: Session = Depends(get_db),
    _: User = Depends(admin_only),
) -> dict:
    return {
        "runtime": get_runtime_monitor().snapshot(),
        "jobs": jobs.stats(db),
    }


@router.post("/jobs/requeue-failed")
def requeue_failed_jobs(
    kind: str | None = None,
    limit: int = 50,
    db: Session = Depends(get_db),
    actor: User = Depends(admin_only),
) -> dict:
    requeued = jobs.requeue_failed(db, kind=kind, limit=limit)
    auth.audit(
        db,
        actor,
        "jobs.requeue_failed",
        "job",
        None,
        {"kind": kind, "requeued": requeued},
    )
    db.commit()
    return {"requeued": requeued}
