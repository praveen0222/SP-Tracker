from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import security
from app.core.rbac import Actor, can
from app.db.session import get_db
from app.models import User
from app.services import sessions

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def resolve_entra_user(db: Session, claims: dict) -> User | None:
    """Finds the invited user for a validated Microsoft ID token: by Entra object id, or on first sign-in by the
    invited e-mail (then the object id is bound, so a later e-mail change can't take over the account)."""
    oid = claims.get("oid")
    user = db.scalar(select(User).where(User.entra_oid == oid)) if oid else None
    if user is None:
        email = (claims.get("preferred_username") or claims.get("email") or "").lower()
        user = db.scalar(select(User).where(func.lower(User.email) == email, User.entra_oid.is_(None))) if email else None
        if user and oid:
            user.entra_oid = oid
    return user


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(security.cookie_name())
    found = sessions.load(db, token) if token else None
    if found is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in required")
    row, sid = found
    if request.method in UNSAFE and not security.csrf_ok(sid, request.headers.get("x-csrf-token")):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Security check failed. Reload the page and try again.")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your account does not have access. Ask an admin.")
    request.state.session_row, request.state.sid = row, sid
    return user


def require(perm: str) -> Callable[..., Actor]:
    def dep(user: User = Depends(current_user)) -> Actor:
        if not can(user, perm):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {perm}")
        return Actor(user=user, channel="web")

    return dep
