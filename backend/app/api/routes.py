from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import service as auth
from app.auth.deps import current_user, require_roles
from app.core.normalize import InvalidTarget
from app.core.status import SUBMITTER_VISIBLE
from app.db.models import Candidate, Role, User
from app.db.session import get_db
from app.intake import service as intake
from app.queue import jobs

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
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
    user: User = Depends(view_roles),
) -> list:
    limit = max(1, min(limit, 500))
    stmt = select(Candidate).order_by(Candidate.id.desc()).limit(limit).offset(max(0, offset))
    if user.role == Role.SUBMITTER.value:
        stmt = stmt.where(Candidate.status.in_([s.value for s in SUBMITTER_VISIBLE]))
    if status:
        stmt = stmt.where(Candidate.status == status.upper())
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
