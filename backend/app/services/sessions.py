"""Server-side sessions behind the HttpOnly cookie (see app.core.security for the design)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import Request, Response
from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import get_settings
from app.core.timeutil import now_utc
from app.models import User, UserSession

TOUCH_EVERY = timedelta(seconds=60)


def aware(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; treat them as UTC."""
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def client_ip(request: Request) -> str | None:
    fwd = request.headers.get("x-forwarded-for", "")
    ip = fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else None)
    return (ip or None) and ip[:45]


def create(db: Session, user: User, method: str, request: Request) -> tuple[str, str, datetime]:
    """Returns (cookie value, CSRF token, absolute expiry). Caller commits."""
    s = get_settings()
    sid = security.new_session_id()
    now = now_utc()
    expires = now + timedelta(hours=s.session_max_hours)
    db.add(UserSession(sid_hash=security.sid_hash(sid), user_id=user.id, method=method, created_at=now,
                       last_seen_at=now, expires_at=expires, ip=client_ip(request),
                       user_agent=(request.headers.get("user-agent") or "")[:255] or None))
    user.last_login_at = now
    return security.encode_session(sid, user.id, expires), security.csrf_token(sid), expires


def set_cookie(response: Response, value: str) -> None:
    s = get_settings()
    # No Max-Age: a browser-session cookie, gone when the browser closes. The JWT and the DB row expire anyway.
    response.set_cookie(security.cookie_name(), value, httponly=True, secure=s.secure_cookies, samesite="strict", path="/")


def clear_cookie(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(security.cookie_name(), path="/", secure=s.secure_cookies, httponly=True, samesite="strict")


def load(db: Session, token: str) -> tuple[UserSession, str] | None:
    """Returns (session row, session id) when the cookie is valid, unrevoked and not idle/expired."""
    try:
        claims = security.decode_session(token)
    except security.AuthError:
        return None
    row = db.scalar(select(UserSession).where(UserSession.sid_hash == security.sid_hash(claims["sid"])))
    now = now_utc()
    if row is None or row.revoked_at is not None or str(row.user_id) != claims["sub"]:
        return None
    idle = timedelta(minutes=get_settings().session_idle_minutes)
    if aware(row.expires_at) <= now or aware(row.last_seen_at) + idle <= now:
        return None
    if now - aware(row.last_seen_at) >= TOUCH_EVERY:
        row.last_seen_at = now
        db.commit()
    return row, claims["sid"]


def revoke(db: Session, row: UserSession) -> None:
    row.revoked_at = now_utc()


def revoke_user(db: Session, user_id: int) -> int:
    """Signs a user out everywhere (deactivated, role changed). Caller commits."""
    r = db.execute(update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
                   .values(revoked_at=now_utc()))
    return r.rowcount or 0


def purge(db: Session) -> int:
    """Deletes sessions that ended more than a day ago (daily maintenance)."""
    cutoff = now_utc() - timedelta(days=1)
    r = db.execute(delete(UserSession).where(or_(UserSession.expires_at < cutoff, UserSession.revoked_at < cutoff)))
    return r.rowcount or 0
