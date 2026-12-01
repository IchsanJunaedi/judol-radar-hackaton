"""Manajemen token individual. Token mentah hanya dikembalikan saat dibuat/dirotasi."""

import hashlib
import hmac
import secrets
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Role, User, utcnow

TOKEN_PREFIX = "jr_"


class AuthError(Exception):
    pass


def generate_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    # Token acak 256-bit: SHA-256 cukup (tidak perlu KDF lambat seperti password).
    return hashlib.sha256(token.encode()).hexdigest()


def audit(
    db: Session,
    actor: User | None,
    action: str,
    entity_type: str,
    entity_id: object = None,
    detail: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_user_id=actor.id if actor else None,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            detail=detail,
        )
    )


def create_user(db: Session, name: str, role: Role, actor: User | None = None) -> tuple[User, str]:
    name = name.strip()
    if not name:
        raise AuthError("name required")
    if db.scalar(select(User).where(User.name == name)):
        raise AuthError("user name already exists")
    token = generate_token()
    user = User(
        name=name, role=Role(role).value, token_hash=hash_token(token), token_prefix=token[:8]
    )
    db.add(user)
    db.flush()
    audit(db, actor, "user.create", "user", user.id, {"name": name, "role": user.role})
    db.commit()
    return user, token


def authenticate(db: Session, token: str) -> User | None:
    if not token or not token.startswith(TOKEN_PREFIX):
        return None
    h = hash_token(token)
    user = db.scalar(select(User).where(User.token_hash == h))
    if user is None or not hmac.compare_digest(user.token_hash, h):
        return None
    if not user.is_active or user.revoked_at is not None:
        return None
    return user


def touch_last_used(db: Session, user: User, now: datetime | None = None) -> None:
    user.last_used_at = now or utcnow()
    db.commit()


def _active_admin_count(db: Session) -> int:
    return len(
        db.scalars(
            select(User.id).where(User.role == Role.ADMIN.value, User.is_active.is_(True))
        ).all()
    )


def revoke_user(db: Session, user: User, actor: User) -> None:
    if user.role == Role.ADMIN.value and user.is_active and _active_admin_count(db) <= 1:
        raise AuthError("cannot revoke the last active admin")
    user.is_active = False
    user.revoked_at = utcnow()
    audit(db, actor, "user.revoke", "user", user.id)
    db.commit()


def rotate_token(db: Session, user: User, actor: User) -> str:
    if not user.is_active:
        raise AuthError("user is revoked")
    token = generate_token()
    user.token_hash = hash_token(token)
    user.token_prefix = token[:8]
    user.token_rotated_at = utcnow()
    audit(db, actor, "user.rotate_token", "user", user.id)
    db.commit()
    return token
