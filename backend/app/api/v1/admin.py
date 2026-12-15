"""Admin: users, reference lists, thresholds, notifier, jobs, AI usage, audit; plus reports."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.api.serializers import shift_out, user_out
from app.api.v1.common import page
from app.core.config import get_settings
from app.core.deps import require
from app.core.rbac import Actor
from app.core.security import hash_password
from app.core.timeutil import today, tz
from app.db.session import get_db
from app.domain.errors import DomainError, NotFound
from app.domain.settings import get_setting, set_setting
from app.models import (
    ROLES,
    AiRun,
    AuditLog,
    CredentialType,
    Director,
    JobRun,
    Notification,
    Placement,
    Requisition,
    Shift,
    Tag,
    User,
)
from app.services import email as email_service
from app.services import notifier, sessions
from app.services.audit import audit

router = APIRouter()
ADMIN, READ, REPORT = require("admin"), require("read"), require("report.send")


# ------------------------------------------------------------------ reference data (read for everyone)
@router.get("/lists", tags=["reference"])
def lists(actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    return {
        "shifts": [{**shift_out(x), "active": x.active, "notes": x.notes} for x in db.scalars(select(Shift).order_by(Shift.label))],
        "directors": [{"id": x.id, "name": x.name, "email": x.email, "phone": x.phone, "region": x.region,
                       "active": x.active} for x in db.scalars(select(Director).order_by(Director.name))],
        "credential_types": [{"id": x.id, "name": x.name, "expires": x.expires, "validity_months": x.validity_months,
                              "required_by_default": x.required_by_default, "active": x.active}
                             for x in db.scalars(select(CredentialType).order_by(CredentialType.name))],
        "tags": [{"id": x.id, "name": x.name, "color": x.color} for x in db.scalars(select(Tag).order_by(Tag.name))],
        "recruiters": [{"id": u.id, "name": u.name} for u in db.scalars(
            select(User).where(User.role.in_(("admin", "recruiter")), User.is_active).order_by(User.name))],
    }


class ShiftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=60)
    start_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    notes: str | None = None
    active: bool = True


class DirectorIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=150)
    email: EmailStr | None = None
    phone: str | None = None
    region: str | None = None
    active: bool = True


class CredTypeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=100)
    expires: bool = False
    validity_months: int | None = Field(None, ge=1, le=120)
    required_by_default: bool = True
    active: bool = True


_LISTS = {"shifts": (Shift, ShiftIn), "directors": (Director, DirectorIn), "credential-types": (CredentialType, CredTypeIn)}


def _save_list_item(db: Session, actor: Actor, kind: str, data: BaseModel, item_id: int | None) -> dict:
    model, _ = _LISTS[kind]
    if item_id is None:
        obj = model(**data.model_dump())
        db.add(obj)
    else:
        obj = db.get(model, item_id)
        if obj is None:
            raise NotFound(kind, item_id)
        for k, v in data.model_dump().items():
            setattr(obj, k, v)
    db.flush()
    audit(db, actor, kind, obj.id, "list_saved", f"{kind} item saved")
    db.commit()
    return {"id": obj.id}


@router.post("/admin/lists/shifts", status_code=201, tags=["admin"])
def add_shift(data: ShiftIn, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    return _save_list_item(db, actor, "shifts", data, None)


@router.put("/admin/lists/shifts/{item_id}", tags=["admin"])
def edit_shift(item_id: int, data: ShiftIn, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    return _save_list_item(db, actor, "shifts", data, item_id)


@router.post("/admin/lists/directors", status_code=201, tags=["admin"])
def add_director(data: DirectorIn, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    return _save_list_item(db, actor, "directors", data, None)


@router.put("/admin/lists/directors/{item_id}", tags=["admin"])
def edit_director(item_id: int, data: DirectorIn, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    return _save_list_item(db, actor, "directors", data, item_id)


@router.post("/admin/lists/credential-types", status_code=201, tags=["admin"])
def add_cred_type(data: CredTypeIn, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    return _save_list_item(db, actor, "credential-types", data, None)


@router.put("/admin/lists/credential-types/{item_id}", tags=["admin"])
def edit_cred_type(item_id: int, data: CredTypeIn, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    return _save_list_item(db, actor, "credential-types", data, item_id)


# ------------------------------------------------------------------ users
class UserIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    name: str = Field(min_length=2, max_length=150)
    role: Literal["admin", "recruiter", "director", "viewer", "finance"]
    is_active: bool = True
    director_id: int | None = None
    password: str | None = Field(None, min_length=10, max_length=200, description="Local sign-in only")


@router.get("/admin/users", tags=["admin"])
def list_users(actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> list[dict]:
    return [user_out(u) for u in db.scalars(select(User).order_by(User.name))]


@router.post("/admin/users", status_code=201, tags=["admin"])
def create_user(data: UserIn, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    if db.scalar(select(User).where(func.lower(User.email) == data.email.lower())):
        raise DomainError("duplicate", "A user with this email already exists.")
    u = User(email=data.email.lower(), name=data.name, role=data.role, is_active=data.is_active,
             director_id=data.director_id, preferences={},
             password_hash=hash_password(data.password) if data.password else None)
    db.add(u)
    db.flush()
    audit(db, actor, "user", u.id, "user_created", f"Invited {u.email} as {u.role}")
    db.commit()
    return user_out(u)


@router.put("/admin/users/{uid}", tags=["admin"])
def update_user(uid: int, data: UserIn, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    u = db.get(User, uid)
    if u is None:
        raise NotFound("User", uid)
    if u.id == actor.user.id and (data.role != "admin" or not data.is_active):
        raise DomainError("self_lockout", "You can't remove your own admin access.")
    access_changed = u.role != data.role or (u.is_active and not data.is_active) or bool(data.password) \
        or u.email != data.email.lower()
    if u.email != data.email.lower():
        u.entra_oid = None  # re-bind to the Microsoft account of the new e-mail at its next sign-in
    u.email, u.name, u.role, u.is_active, u.director_id = (data.email.lower(), data.name, data.role,
                                                           data.is_active, data.director_id)
    if data.password:
        u.password_hash = hash_password(data.password)
        u.failed_logins, u.locked_until = 0, None
    if access_changed and u.id != actor.user.id:
        sessions.revoke_user(db, u.id)  # role, access or password changed: signed out everywhere at once
    audit(db, actor, "user", u.id, "user_updated", f"{u.email}: role {u.role}, active {u.is_active}")
    db.commit()
    return user_out(u)


# ------------------------------------------------------------------ thresholds
class ThresholdsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    critical: int = Field(ge=1, le=365)
    urgent: int = Field(ge=1, le=365)
    warning: int = Field(ge=1, le=365)
    competency_urgent: int = Field(ge=1, le=365)
    competency_warning: int = Field(ge=1, le=365)
    past_end_grace_days: int = Field(ge=0, le=60)


@router.get("/admin/settings/thresholds", tags=["admin"])
def get_thresholds(actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    return get_setting(db, "thresholds")


@router.put("/admin/settings/thresholds", tags=["admin"])
def put_thresholds(data: ThresholdsIn, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    if not data.critical < data.urgent < data.warning:
        raise DomainError("bad_thresholds", "Use critical < urgent < warning.", 422)
    if not data.competency_urgent < data.competency_warning:
        raise DomainError("bad_thresholds", "Competency urgent must be less than warning.", 422)
    set_setting(db, "thresholds", data.model_dump())
    audit(db, actor, "settings", None, "thresholds_updated", "Alert thresholds updated", data.model_dump())
    db.commit()
    return data.model_dump()


# ------------------------------------------------------------------ notifier
class Sections(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expiring: bool = True
    past_end: bool = True
    renewals: bool = True
    onboarding: bool = True
    credentials: bool = True
    requisitions: bool = True


class NotifierIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto_send: bool = False
    frequency: Literal["daily", "weekly"] = "daily"
    weekday: int = Field(0, ge=0, le=6)
    hour: int = Field(7, ge=0, le=23)
    recipients: list[EmailStr] = Field(default_factory=list, max_length=50)
    recipient_roles: list[Literal["admin", "recruiter", "director", "viewer", "finance"]] = Field(default_factory=list)
    sections: Sections = Field(default_factory=Sections)
    send_combined: bool = True
    send_to_directors: bool = False
    send_to_recruiters: bool = False


def _notifier_state(db: Session) -> dict:
    s = get_settings()
    cfg = get_setting(db, "notifier")
    return {"config": cfg, "env": {"notifier_enabled": s.notifier_enabled, "notifier_auto_send": s.notifier_auto_send,
                                   **email_service.status()},
            "effective_auto_send": bool(s.notifier_enabled and s.notifier_auto_send and cfg.get("auto_send")),
            "recipients_resolved": notifier.recipients(db) if cfg.get("send_combined", True) else [],
            "personal": [{"kind": sc.kind, "id": sc.id, "name": sc.name, "to": to}
                         for sc, to in notifier.personal_audiences(db)],
            "timezone": s.app_timezone}


@router.get("/admin/notifier", tags=["notifier"])
def get_notifier(actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    return _notifier_state(db)


@router.put("/admin/notifier", tags=["notifier"])
def put_notifier(data: NotifierIn, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    cfg = get_setting(db, "notifier")
    cfg.update(data.model_dump(mode="json"))
    set_setting(db, "notifier", cfg)
    audit(db, actor, "settings", None, "notifier_updated", "Notifier configuration updated")
    db.commit()
    return _notifier_state(db)


@router.get("/admin/notifier/preview", response_class=HTMLResponse, tags=["notifier"])
def preview_notifier(kind: Literal["director", "recruiter"] | None = None, id: int | None = None,  # noqa: A002
                     actor: Actor = Depends(REPORT), db: Session = Depends(get_db)) -> HTMLResponse:
    scope = None
    if kind and id is not None:
        if kind == "director":
            d = db.get(Director, id)
            if d is None:
                raise NotFound("Director", id)
            scope = notifier.Scope("director", d.id, d.name)
        else:
            u = db.get(User, id)
            if u is None:
                raise NotFound("User", id)
            scope = notifier.Scope("recruiter", u.id, u.name)
    _, html, _ = notifier.render_report(db, scope)
    return HTMLResponse(html, headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data: https:"})


@router.post("/admin/notifier/send-now", tags=["notifier"])
def send_now(actor: Actor = Depends(REPORT), db: Session = Depends(get_db)) -> dict:
    return notifier.send_report(db, actor, trigger="manual")


# ------------------------------------------------------------------ jobs
JOB_INFO = {
    "daily_maintenance": "Rolls statuses by date (Inbound→On Site, past-end review, auto-complete) and refreshes alerts.",
    "notifier_report": "Sends the combined report when auto-send is on and it is due.",
}


@router.get("/admin/jobs", tags=["jobs"])
def jobs(actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    out = []
    for name, desc in JOB_INFO.items():
        last = db.scalar(select(JobRun).where(JobRun.job == name).order_by(JobRun.started_at.desc()).limit(1))
        out.append({"job": name, "description": desc, "last_run": None if last is None else {
            "started_at": last.started_at.isoformat(), "status": last.status, "trigger": last.trigger,
            "result": last.result}})
    runs = db.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(30))
    return {"jobs": out, "recent": [{"job": r.job, "trigger": r.trigger, "status": r.status,
                                     "started_at": r.started_at.isoformat(), "result": r.result} for r in runs]}


@router.post("/admin/jobs/{job}/run", tags=["jobs"])
def run_job(job: Literal["daily_maintenance", "notifier_report"], actor: Actor = Depends(ADMIN)) -> dict:
    from app.worker.tasks import JOBS

    r = JOBS[job].delay(trigger="manual")
    return {"queued": True, "task_id": r.id}


# ------------------------------------------------------------------ AI usage, audit, notifications
@router.get("/admin/ai-usage", tags=["admin"])
def ai_usage(days: int = 30, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    since = datetime.now(tz()) - timedelta(days=max(1, min(days, 365)))
    rows = db.execute(select(AiRun.feature, func.count(), func.sum(AiRun.prompt_tokens), func.sum(AiRun.completion_tokens),
                             func.sum(case((AiRun.blocked.is_(True), 1), else_=0)))
                      .where(AiRun.created_at >= since).group_by(AiRun.feature)).all()
    blocked = db.scalars(select(AiRun).where(AiRun.blocked.is_(True), AiRun.created_at >= since)
                         .order_by(AiRun.created_at.desc()).limit(20))
    s = get_settings()
    return {"model": s.azure_openai_deployment, "configured": s.ai_configured,
            "by_feature": [{"feature": f, "runs": n, "prompt_tokens": int(p or 0), "completion_tokens": int(c or 0),
                            "blocked": int(b or 0)} for f, n, p, c, b in rows],
            "recent_blocks": [{"at": r.created_at.isoformat(), "user_id": r.user_id, "reason": r.block_reason}
                              for r in blocked]}


@router.get("/admin/audit", tags=["admin"])
def audit_log(entity_type: str | None = None, action: str | None = None, channel: str | None = None,
              limit: int = 100, offset: int = 0, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    stmt = select(AuditLog)
    for col, val in ((AuditLog.entity_type, entity_type), (AuditLog.action, action), (AuditLog.channel, channel)):
        if val:
            stmt = stmt.where(col == val)
    return page(db, stmt.order_by(AuditLog.at.desc()), limit, offset, lambda a: {
        "id": a.id, "at": a.at.isoformat(), "actor": a.actor, "channel": a.channel, "entity_type": a.entity_type,
        "entity_id": a.entity_id, "action": a.action, "summary": a.summary})


@router.get("/admin/notifications", tags=["admin"])
def notifications(limit: int = 50, offset: int = 0, actor: Actor = Depends(ADMIN), db: Session = Depends(get_db)) -> dict:
    return page(db, select(Notification).order_by(Notification.created_at.desc()), limit, offset, lambda n: {
        "id": n.id, "kind": n.kind, "to": n.to, "subject": n.subject, "status": n.status, "error": n.error,
        "created_at": n.created_at.isoformat(), "sent_at": n.sent_at.isoformat() if n.sent_at else None})


# ------------------------------------------------------------------ reports
@router.get("/reports/activity", tags=["reports"])
def activity_report(start: date | None = None, end: date | None = None, actor: Actor = Depends(READ),
                    db: Session = Depends(get_db)) -> dict:
    end = end or today()
    start = start or end - timedelta(days=30)
    lo = datetime.combine(start, time.min, tz())
    hi = datetime.combine(end + timedelta(days=1), time.min, tz())
    started = db.scalar(select(func.count()).select_from(Placement).where(Placement.start_date.between(start, end))) or 0
    ended = db.scalar(select(func.count()).select_from(Placement).where(
        Placement.status.in_(("Completed", "Terminated")), Placement.end_date.between(start, end))) or 0
    reqs = db.scalar(select(func.count()).select_from(Requisition).where(Requisition.created_at.between(lo, hi))) or 0
    by_action = db.execute(select(AuditLog.action, func.count()).where(AuditLog.at.between(lo, hi))
                           .group_by(AuditLog.action).order_by(func.count().desc()).limit(15)).all()
    by_user = db.execute(select(AuditLog.actor, func.count()).where(AuditLog.at.between(lo, hi), AuditLog.channel != "system")
                         .group_by(AuditLog.actor).order_by(func.count().desc()).limit(10)).all()
    return {"start": start.isoformat(), "end": end.isoformat(), "placements_started": started,
            "placements_ended": ended, "requisitions_created": reqs,
            "by_action": [{"action": a, "count": n} for a, n in by_action],
            "by_user": [{"user": u, "count": n} for u, n in by_user]}


@router.get("/reports/business", tags=["reports"])
def business_report(actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    from app.domain.alerts import dashboard

    d = dashboard(db)
    by_director = db.execute(select(Director.name, func.count()).join(Placement, Placement.director_id == Director.id)
                             .where(Placement.status == "On Site").group_by(Director.name)).all()
    return {**d, "by_director": [{"director": n, "on_site": c} for n, c in by_director], "roles": list(ROLES)}
