from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth import service
from app.core.monitoring import get_auth_rate_limiter
from app.db.models import Role, User
from app.db.session import get_db

_bearer = HTTPBearer(auto_error=False)


def current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    client_key = request.client.host if request.client else "unknown"
    limiter = get_auth_rate_limiter()
    allowed, retry_after = limiter.check_allowed(client_key)
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"too many failed authentication attempts; retry after {int(retry_after) + 1}s",
            headers={"Retry-After": str(int(retry_after) + 1)},
        )

    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "invalid or missing token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if creds is None:
        limiter.record_failure(client_key)
        raise unauthorized
    user = service.authenticate(db, creds.credentials)
    if user is None:
        limiter.record_failure(client_key)
        raise unauthorized
    limiter.record_success(client_key)
    service.touch_last_used(db, user)
    return user


def require_roles(*roles: Role) -> Callable[..., User]:
    allowed = {r.value for r in roles} | {Role.ADMIN.value}  # admin = akses penuh

    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "insufficient role")
        return user

    return dep
