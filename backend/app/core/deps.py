from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rbac import Actor, can
from app.core.security import AuthError, decode_token
from app.db.session import get_db
from app.models import User


def _bearer(request: Request) -> str:
    h = request.headers.get("authorization", "")
    if not h.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in required")
    return h[7:].strip()


def resolve_user(db: Session, claims: dict) -> User | None:
    s = get_settings()
    if s.auth_mode == "local":
        return db.get(User, int(claims["sub"]))
    oid = claims.get("oid")
    user = db.scalar(select(User).where(User.entra_oid == oid)) if oid else None
    if user is None:  # first SSO sign-in: match the invited e-mail, then bind the Entra object id
        email = (claims.get("preferred_username") or claims.get("email") or "").lower()
        user = db.scalar(select(User).where(func.lower(User.email) == email)) if email else None
        if user and oid:
            user.entra_oid = oid
            db.commit()
    return user


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    try:
        claims = decode_token(_bearer(request))
    except AuthError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired session") from None
    user = resolve_user(db, claims)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account does not have access. Ask an admin.")
    return user


def require(perm: str) -> Callable[..., Actor]:
    def dep(user: User = Depends(current_user)) -> Actor:
        if not can(user, perm):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {perm}")
        return Actor(user=user, channel="web")

    return dep
