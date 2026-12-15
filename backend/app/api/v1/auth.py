"""Sign-in, sign-out and the current user. See app.core.security for how sessions are protected."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from datetime import timedelta
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.serializers import user_out
from app.core import security
from app.core.config import get_settings
from app.core.deps import current_user, resolve_entra_user
from app.core.rbac import PERMISSIONS, Actor
from app.core.timeutil import now_utc
from app.db.session import get_db
from app.models import User
from app.services import sessions
from app.services.audit import audit

router = APIRouter(tags=["auth"])
OIDC_COOKIE = "spt_oidc"
OIDC_PATH = "/api/v1/auth/microsoft"


@router.get("/auth/config")
def auth_config() -> dict:
    """Public: tells the web app how to sign in. Holds no IDs, keys or tenant details."""
    s = get_settings()
    return {"mode": s.auth_mode, "app_name": s.app_name, "timezone": s.app_timezone,
            "ai_enabled": s.ai_configured, "email_enabled": s.email_enabled}


# ------------------------------------------------------------------ local sign-in (development)
class _Limiter:
    """At most `limit` attempts per `window` seconds per client address (per API instance)."""

    def __init__(self, limit: int, window: int):
        self.limit, self.window, self.hits, self.lock = limit, window, defaultdict(deque), threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and q[0] <= now - self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True


login_limiter = _Limiter(limit=10, window=300)
BAD_LOGIN = "Email or password is incorrect."


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


def _signed_in(db: Session, user: User, method: str, request: Request, body: dict | None = None,
               redirect_to: str | None = None):  # noqa: ANN202
    value, csrf, _ = sessions.create(db, user, method, request)
    audit(db, Actor(user=user), "user", user.id, "signed_in", f"Signed in ({method}) from {sessions.client_ip(request)}")
    db.commit()
    resp = RedirectResponse(redirect_to, 303) if redirect_to else JSONResponse({**(body or {}), "csrf_token": csrf})
    sessions.set_cookie(resp, value)
    return resp


@router.post("/auth/login")
def login(data: LoginIn, request: Request, db: Session = Depends(get_db)):  # noqa: ANN201
    s = get_settings()
    if s.auth_mode != "local":
        raise HTTPException(404, "Local sign-in is disabled; use Microsoft sign-in.")
    if not login_limiter.allow(sessions.client_ip(request) or "?"):
        raise HTTPException(429, "Too many sign-in attempts. Wait a few minutes and try again.")
    u = db.scalar(select(User).where(func.lower(User.email) == data.email.lower()))
    now = now_utc()
    locked = sessions.aware(u.locked_until) if u is not None else None
    if locked and locked > now:
        raise HTTPException(423, f"Too many wrong passwords. This account is locked for {s.login_lock_minutes} minutes.")
    ok = security.verify_password(data.password, u.password_hash if u else None)
    if u is None or not u.is_active or not ok:
        if u is not None and not ok:
            u.failed_logins = (u.failed_logins or 0) + 1
            if u.failed_logins >= s.login_max_failures:
                u.failed_logins, u.locked_until = 0, now + timedelta(minutes=s.login_lock_minutes)
                audit(db, Actor(user=None), "user", u.id, "locked", "Locked after repeated wrong passwords")
            db.commit()
        raise HTTPException(401, BAD_LOGIN)
    u.failed_logins, u.locked_until = 0, None
    return _signed_in(db, u, "local", request, body={"user": user_out(u)})


# ------------------------------------------------------------------ Microsoft Entra ID
def _safe_next(path: str | None) -> str:
    """Only same-site relative paths, so the sign-in can't be used to redirect people to another site."""
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path or path.startswith("/api/"):
        return "/"
    return path[:300]


def _login_error(code: str) -> RedirectResponse:
    resp = RedirectResponse(f"/?login_error={quote(code)}", 303)
    resp.delete_cookie(OIDC_COOKIE, path=OIDC_PATH)
    return resp


@router.get("/auth/microsoft/start")
def microsoft_start(next: str | None = Query(None, max_length=300)) -> RedirectResponse:  # noqa: A002
    s = get_settings()
    if s.auth_mode != "entra":
        raise HTTPException(404, "Microsoft sign-in is not configured.")
    url, cookie = security.start_entra_login(_safe_next(next))
    resp = RedirectResponse(url, 303)
    # SameSite=Lax (not Strict): this cookie must come back on Microsoft's redirect to our callback.
    resp.set_cookie(OIDC_COOKIE, cookie, max_age=int(security.OIDC_COOKIE_TTL.total_seconds()), httponly=True,
                    secure=s.secure_cookies, samesite="lax", path=OIDC_PATH)
    return resp


@router.get("/auth/microsoft/callback")
def microsoft_callback(request: Request, code: str | None = Query(None, max_length=4000),
                       state: str | None = Query(None, max_length=200), error: str | None = Query(None, max_length=200),
                       db: Session = Depends(get_db)):  # noqa: ANN201
    if get_settings().auth_mode != "entra":
        raise HTTPException(404, "Microsoft sign-in is not configured.")
    if error or not code:
        return _login_error("cancelled" if error == "access_denied" else "microsoft")
    try:
        claims, next_path = security.finish_entra_login(code, state or "", request.cookies.get(OIDC_COOKIE))
    except security.AuthError:
        return _login_error("verify")
    user = resolve_entra_user(db, claims)
    if user is None or not user.is_active:
        db.rollback()
        return _login_error("no_access")
    resp = _signed_in(db, user, "entra", request, redirect_to=_safe_next(next_path))
    resp.delete_cookie(OIDC_COOKIE, path=OIDC_PATH)
    return resp


# ------------------------------------------------------------------ session
@router.post("/auth/logout")
def logout(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> JSONResponse:
    sessions.revoke(db, request.state.session_row)
    audit(db, Actor(user=user), "user", user.id, "signed_out", "Signed out")
    db.commit()
    entra = get_settings().auth_mode == "entra"
    resp = JSONResponse({"logout_url": security.entra_logout_url() if entra else None})
    sessions.clear_cookie(resp)
    return resp


@router.get("/me")
def me(request: Request, user: User = Depends(current_user)) -> dict:
    perms = sorted(p for p, roles in PERMISSIONS.items() if user.role in roles)
    s = get_settings()
    return {**user_out(user), "permissions": perms, "csrf_token": security.csrf_token(request.state.sid),
            "session": {"idle_minutes": s.session_idle_minutes,
                        "expires_at": sessions.aware(request.state.session_row.expires_at).isoformat()}}


class PrefsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Literal["light", "dark", "system"] | None = None
    tone: Literal["professional", "friendly", "brief"] | None = None
    detail: Literal["concise", "detailed"] | None = None
    default_page: str | None = Field(None, max_length=60)


@router.patch("/me/preferences")
def set_prefs(data: PrefsIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    prefs = dict(user.preferences or {})
    prefs.update(data.model_dump(exclude_none=True))
    user = db.merge(user)
    user.preferences = prefs
    db.commit()
    return user_out(user)
