"""The notifier report: one e-mail summarising everything that needs attention.

Who gets what (Admin > Notifier):
  * Combined report: everything, to the listed addresses and the chosen roles.
  * Per director: each active director gets ONLY their own items: placements where they are the director,
    plus onboarding, credentials and open requisitions at the accounts where they have those placements.
  * Per recruiter: each active recruiter gets ONLY the hires and candidates assigned to them
    (onboarding they own, technicians they recruited, and those technicians' placements and credentials).
A personal report with nothing in it is not sent.

Sent manually ("Send now") or on a schedule. Both need NOTIFIER_ENABLED=true; scheduled sending also needs
NOTIFIER_AUTO_SEND=true and "Send automatically" in Admin. Actual delivery also needs EMAIL_ENABLED=true."""
from __future__ import annotations

from dataclasses import dataclass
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
    Director,
    Lead,
    Onboarding,
    Placement,
    Requisition,
    Technician,
    TechnicianCredential,
    User,
)
from app.services.audit import audit
from app.services.email import queue_email, render


@dataclass(frozen=True)
class Scope:
    """Limits a report to one person's items. kind: director | recruiter."""
    kind: str
    id: int
    name: str


def _scope_filter(db: Session, scope: Scope | None) -> dict | None:
    """Returns the allowed ids for a scope: technicians, accounts, onboarding owner, requisitions."""
    if scope is None:
        return None
    if scope.kind == "director":
        rows = db.execute(select(Placement.technician_id, Placement.account_id)
                          .where(Placement.director_id == scope.id, Placement.status.in_(("On Site", "Inbound")))).all()
        return {"placement_director": scope.id, "techs": {r[0] for r in rows}, "accounts": {r[1] for r in rows},
                "onboarding_owner": None, "reqs": None}
    techs = set(db.scalars(select(Onboarding.technician_id).where(Onboarding.recruiter_id == scope.id)))
    leads = db.execute(select(Lead.technician_id, Lead.requisition_id).where(Lead.recruiter_id == scope.id)).all()
    techs |= {t for t, _ in leads if t}
    return {"placement_director": None, "techs": techs, "accounts": set(), "onboarding_owner": scope.id,
            "reqs": {r for _, r in leads if r}}


def build_report(db: Session, scope: Scope | None = None) -> dict:
    cfg, th, t = get_setting(db, "notifier"), thresholds(db), today()
    sec = cfg["sections"]
    f = _scope_filter(db, scope)
    q = select(Placement).where(Placement.status == "On Site").order_by(Placement.end_date)
    if f and f["placement_director"]:
        q = q.where(Placement.director_id == f["placement_director"])
    elif f:
        q = q.where(Placement.technician_id.in_(f["techs"] or {-1}))
    on_site = list(db.scalars(q))
    ctx: dict = {"today": us_date(t), "sections": sec, "thresholds": th, "audience": scope.name if scope else None}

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
        oq = select(Onboarding).where(Onboarding.status == "Pending")
        if f and f["onboarding_owner"]:
            oq = oq.where(Onboarding.recruiter_id == f["onboarding_owner"])
        elif f:
            oq = oq.where(Onboarding.account_id.in_(f["accounts"] or {-1}))
        ctx["onboarding"] = [{"tech": o.technician.full_name, "account": o.account.name if o.account else "—",
                              "start": us_date(o.start_date), "bg": o.background, "med": o.medical,
                              "comp": o.competency} for o in db.scalars(oq)]
    if sec.get("credentials"):
        horizon = t + timedelta(days=th["competency_warning"])
        cq = (select(TechnicianCredential).join(CredentialType).join(Technician)
              .where(TechnicianCredential.expires_on.is_not(None), TechnicianCredential.expires_on <= horizon,
                     Technician.workforce_status == "Active").order_by(TechnicianCredential.expires_on))
        if f:
            cq = cq.where(TechnicianCredential.technician_id.in_(f["techs"] or {-1}))
        ctx["credentials"] = [{"tech": c.technician.full_name, "name": c.credential_type.name,
                               "expires": us_date(c.expires_on), "days": (c.expires_on - t).days}
                              for c in db.scalars(cq)]
    if sec.get("requisitions"):
        rq = select(Requisition).where(Requisition.status == "Open")
        if f and f["reqs"] is not None:
            rq = rq.where(Requisition.id.in_(f["reqs"] or {-1}))
        elif f:
            rq = rq.where(Requisition.account_id.in_(f["accounts"] or {-1}))
        ctx["requisitions"] = [{"account": r.account.name, "type": r.req_type,
                                "shift": r.shift.label if r.shift else "—", "start": us_date(r.requested_start)}
                               for r in db.scalars(rq)]
    counts = [len(v) for v in (ctx.get("expiring") or {}).values()]
    ctx["headline"] = {"expiring": sum(counts), "past_end": len(ctx.get("past_end", [])),
                       "onboarding": len(ctx.get("onboarding", [])), "credentials": len(ctx.get("credentials", []))}
    ctx["is_empty"] = not (sum(ctx["headline"].values()) or ctx.get("requisitions") or ctx.get("renewals"))
    return ctx


def render_report(db: Session, scope: Scope | None = None) -> tuple[str, str, bool]:
    """Returns (subject, html, is_empty)."""
    ctx = build_report(db, scope)
    lead = "Your SP Tracker report" if scope else "SP Tracker daily report"
    subject = f"{lead} – {ctx['today']}: {ctx['headline']['expiring']} expiring, {ctx['headline']['past_end']} past end"
    return subject, render("report.html", **ctx), ctx["is_empty"]


def recipients(db: Session) -> list[str]:
    """Recipients of the combined report."""
    cfg = get_setting(db, "notifier")
    emails = {e.strip().lower() for e in cfg.get("recipients", []) if e and "@" in e}
    roles = cfg.get("recipient_roles") or []
    if roles:
        emails |= {u.email for u in db.scalars(select(User).where(User.role.in_(roles), User.is_active))}
    return sorted(emails)


def personal_audiences(db: Session) -> list[tuple[Scope, list[str]]]:
    """(scope, e-mail addresses) for every director/recruiter who should get a personal report."""
    cfg, out = get_setting(db, "notifier"), []
    if cfg.get("send_to_directors"):
        for d in db.scalars(select(Director).where(Director.active).order_by(Director.name)):
            to = {d.email.lower()} if d.email else set()
            to |= {u.email for u in db.scalars(select(User).where(User.director_id == d.id, User.is_active))}
            if to:
                out.append((Scope("director", d.id, d.name), sorted(to)))
    if cfg.get("send_to_recruiters"):
        for u in db.scalars(select(User).where(User.role == "recruiter", User.is_active).order_by(User.name)):
            out.append((Scope("recruiter", u.id, u.name), [u.email]))
    return out


def send_report(db: Session, actor: Actor, trigger: str = "manual") -> dict:
    s = get_settings()
    if not s.notifier_enabled:
        raise DomainError("notifier_disabled",
                          "The notifier is switched off for this environment (NOTIFIER_ENABLED=false).", 409)
    cfg = get_setting(db, "notifier")
    created_by = actor.user.id if actor.user else None
    queued: list[tuple[int, list[str], str]] = []
    if cfg.get("send_combined", True):
        to = recipients(db)
        if to:
            subject, html, _ = render_report(db)
            queued.append((queue_email(db, to=to, subject=subject, html=html, kind="report", created_by_id=created_by).id,
                           to, subject))
    skipped = 0
    for scope, to in personal_audiences(db):
        subject, html, empty = render_report(db, scope)
        if empty:
            skipped += 1
            continue
        n = queue_email(db, to=to, subject=subject, html=html, kind="report", created_by_id=created_by,
                        related_type=scope.kind, related_id=scope.id)
        queued.append((n.id, to, subject))
    if not queued:
        if skipped:
            raise DomainError("nothing_to_send", "Nobody has anything that needs attention today, so no report was sent.", 422)
        raise DomainError("no_recipients", "Add at least one recipient, or turn on per-director / per-recruiter "
                                           "reports, in Admin → Notifier.", 422)
    cfg["last_sent_on"] = today().isoformat()
    set_setting(db, "notifier", cfg)
    everyone = sorted({e for _, to, _ in queued for e in to})
    audit(db, actor, "notifier", queued[0][0], "report_queued",
          f"{len(queued)} report e-mail(s) queued for {len(everyone)} recipient(s) ({trigger})")
    db.commit()
    from app.worker.tasks import send_notification

    for nid, _, _ in queued:
        send_notification.delay(nid)
    return {"notification_ids": [q[0] for q in queued], "emails": len(queued), "recipients": everyone,
            "subject": queued[0][2], "skipped_empty": skipped, "email_enabled": s.email_enabled}


def due_now(db: Session, now: datetime | None = None) -> bool:
    """True when the scheduled report should go out this hour."""
    s, cfg = get_settings(), get_setting(db, "notifier")
    if not (s.notifier_enabled and s.notifier_auto_send and cfg.get("auto_send")):
        return False
    now = now or datetime.now(tz())
    if now.hour != int(cfg.get("hour", 7)) or cfg.get("last_sent_on") == now.date().isoformat():
        return False
    return cfg.get("frequency") == "daily" or now.weekday() == int(cfg.get("weekday", 0))
