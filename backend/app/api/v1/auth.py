from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.serializers import user_out
from app.core.config import get_settings
from app.core.deps import current_user
from app.core.rbac import PERMISSIONS
from app.core.security import create_local_token, verify_password
from app.db.session import get_db
from app.models import User

router = APIRouter(tags=["auth"])


@router.get("/auth/config")
def auth_config() -> dict:
    """Public: tells the web app how to sign in."""
    s = get_settings()
    return {"mode": s.auth_mode, "tenant_id": s.entra_tenant_id or None, "api_client_id": s.entra_api_client_id or None,
            "spa_client_id": s.entra_spa_client_id or None, "app_name": s.app_name, "timezone": s.app_timezone,
            "ai_enabled": s.ai_configured, "email_enabled": s.email_enabled}


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


@router.post("/auth/login")
def login(data: LoginIn, db: Session = Depends(get_db)) -> dict:
    if get_settings().auth_mode != "local":
        raise HTTPException(404, "Local sign-in is disabled; use Microsoft sign-in.")
    u = db.scalar(select(User).where(func.lower(User.email) == data.email.lower()))
    if u is None or not u.is_active or not u.password_hash or not verify_password(data.password, u.password_hash):
        raise HTTPException(401, "Email or password is incorrect.")
    return {"access_token": create_local_token(u.id, u.email), "token_type": "bearer", "user": user_out(u)}


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    perms = sorted(p for p, roles in PERMISSIONS.items() if user.role in roles)
    return {**user_out(user), "permissions": perms}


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
