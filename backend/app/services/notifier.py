"""The combined notifier report: one e-mail summarising everything that needs attention.
Sent manually ("Send now") or automatically on a schedule. Both paths require NOTIFIER_ENABLED=true;
automatic sending also needs NOTIFIER_AUTO_SEND=true and auto_send switched on in Admin."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rbac import Actor
from app.core.timeutil import today, tz, us_date
from app.domain.errors import DomainError
from app.domain.ops import days_left, severity
from app.domain.settings import get_setting, set_setting, thresholds
from app.models import (
    CredentialType,
    Onboarding,
    Placement,
    Requisition,
    Technician,
    TechnicianCredential,
    User,
)
from app.services.audit import audit
from app.services.email import queue_email, render


def build_report(db: Session) -> dict:
    cfg, th, t = get_setting(db, "notifier"), thresholds(db), today()
    sec = cfg["sections"]
    on_site = list(db.scalars(select(Placement).where(Placement.status == "On Site").order_by(Placement.end_date)))
    ctx: dict = {"today": us_date(t), "sections": sec, "thresholds": th}

    def row(p: Placement) -> dict:
        return {"tech": p.technician.full_name, "account": p.account.name, "end": us_date(p.end_date),
                "days": days_left(p), "stage": p.renewal_stage or "Not started",
                "director": p.director.name if p.director else "—"}

    if sec.get("expiring"):
        ctx["expiring"] = {lvl: [row(p) for p in on_site if not p.needs_review and severity(days_left(p), th) == lvl]
                           for lvl in ("critical", "urgent", "warning")}
    if sec.get("past_end"):
        ctx["past_end"] = [row(p) for p in on_site if p.needs_review]
    if sec.get("renewals"):
        stages: dict[str, int] = {}
        for p in on_site:
            if p.renewal_stage:
                stages[p.renewal_stage] = stages.get(p.renewal_stage, 0) + 1
        ctx["renewals"] = stages
    if sec.get("onboarding"):
        ctx["onboarding"] = [{"tech": o.technician.full_name, "account": o.account.name if o.account else "—",
                              "start": us_date(o.start_date), "bg": o.background, "med": o.medical,
                              "comp": o.competency}
                             for o in db.scalars(select(Onboarding).where(Onboarding.status == "Pending"))]
    if sec.get("credentials"):
        horizon = t + timedelta(days=th["competency_warning"])
        q = (select(TechnicianCredential).join(CredentialType).join(Technician)
             .where(TechnicianCredential.expires_on.is_not(None), TechnicianCredential.expires_on <= horizon,
                    Technician.workforce_status == "Active").order_by(TechnicianCredential.expires_on))
        ctx["credentials"] = [{"tech": c.technician.full_name, "name": c.credential_type.name,
                               "expires": us_date(c.expires_on), "days": (c.expires_on - t).days}
                              for c in db.scalars(q)]
    if sec.get("requisitions"):
        ctx["requisitions"] = [{"account": r.account.name, "type": r.req_type,
                                "shift": r.shift.label if r.shift else "—", "start": us_date(r.requested_start)}
                               for r in db.scalars(select(Requisition).where(Requisition.status == "Open"))]
    counts = [len(v) for v in (ctx.get("expiring") or {}).values()]
    ctx["headline"] = {"expiring": sum(counts), "past_end": len(ctx.get("past_end", [])),
                       "onboarding": len(ctx.get("onboarding", [])), "credentials": len(ctx.get("credentials", []))}
    return ctx


def render_report(db: Session) -> tuple[str, str]:
    ctx = build_report(db)
    subject = (f"SP Tracker daily report – {ctx['today']}: {ctx['headline']['expiring']} expiring, "
               f"{ctx['headline']['past_end']} past end")
    return subject, render("report.html", **ctx)


def recipients(db: Session) -> list[str]:
    cfg = get_setting(db, "notifier")
    emails = {e.strip().lower() for e in cfg.get("recipients", []) if e and "@" in e}
    roles = cfg.get("recipient_roles") or []
    if roles:
        emails |= {u.email for u in db.scalars(select(User).where(User.role.in_(roles), User.is_active))}
    return sorted(emails)


def send_report(db: Session, actor: Actor, trigger: str = "manual") -> dict:
    s = get_settings()
    if not s.notifier_enabled:
        raise DomainError("notifier_disabled",
                          "The notifier is switched off for this environment (NOTIFIER_ENABLED=false).", 409)
    to = recipients(db)
    if not to:
        raise DomainError("no_recipients", "Add at least one recipient in Admin → Notifier.", 422)
    subject, html = render_report(db)
    n = queue_email(db, to=to, subject=subject, html=html, kind="report",
                    created_by_id=actor.user.id if actor.user else None)
    cfg = get_setting(db, "notifier")
    cfg["last_sent_on"] = today().isoformat()
    set_setting(db, "notifier", cfg)
    audit(db, actor, "notifier", n.id, "report_queued", f"Combined report queued for {len(to)} recipient(s) ({trigger})")
    db.commit()
    from app.worker.tasks import send_notification

    send_notification.delay(n.id)
    return {"notification_id": n.id, "recipients": to, "subject": subject, "email_enabled": s.email_enabled}


def due_now(db: Session, now: datetime | None = None) -> bool:
    """True when the scheduled report should go out this hour."""
    s, cfg = get_settings(), get_setting(db, "notifier")
    if not (s.notifier_enabled and s.notifier_auto_send and cfg.get("auto_send")):
        return False
    now = now or datetime.now(tz())
    if now.hour != int(cfg.get("hour", 7)) or cfg.get("last_sent_on") == now.date().isoformat():
        return False
    return cfg.get("frequency") == "daily" or now.weekday() == int(cfg.get("weekday", 0))
