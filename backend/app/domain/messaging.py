"""Nudges to new hires and renewal requests to hospitals. These are real e-mails (queued, then delivered)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rbac import Actor
from app.core.timeutil import now_utc, us_date
from app.domain.errors import DomainError
from app.domain.ops import _get, set_renewal_stage
from app.models import Onboarding, Placement
from app.schemas.ops import NudgeRequest, RenewalChange
from app.services.audit import audit
from app.services.email import queue_email, render


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in text.replace("\r", "").split("\n\n") if p.strip()]


def _dispatch(nid: int) -> None:
    from app.worker.tasks import send_notification

    send_notification.delay(nid)


def default_nudge(o: Onboarding, sender: str) -> tuple[str, str]:
    pending = [n for n, v in (("background check", o.background), ("medical clearance", o.medical),
                              ("competency assessment", o.competency)) if v != "Clear"]
    first = o.technician.full_name.split()[0]
    where = f" at {o.account.name}" if o.account else ""
    start = f" starting {us_date(o.start_date)}" if o.start_date else ""
    items = ", ".join(pending) if pending else "your remaining onboarding items"
    subject = f"Reminder: {items} for your upcoming assignment"
    body = (f"Hi {first},\n\nThank you for moving forward with the assignment{where}{start}. "
            f"To keep your start date on track, we still need your {items}.\n\n"
            f"Please complete these as soon as you can, and reply to this e-mail if anything is in the way."
            f"\n\nThank you,\n{sender}")
    return subject, body


def nudge_onboarding(db: Session, actor: Actor, onb_id: int, data: NudgeRequest) -> dict:
    o = _get(db, Onboarding, onb_id, "Onboarding record")
    if not o.technician.email:
        raise DomainError("no_email", f"{o.technician.full_name} has no e-mail address on file.", 422)
    sender = actor.user.name if actor.user else "The staffing team"
    subject, body = default_nudge(o, sender)
    subject, body = data.subject or subject, data.message or body
    html = render("message.html", subject=subject, paragraphs=_paragraphs(body), action_url=None,
                  action_label=None, sender_name=sender)
    n = queue_email(db, to=[o.technician.email], subject=subject, html=html, kind="nudge",
                    related_type="onboarding", related_id=o.id, created_by_id=actor.user.id if actor.user else None)
    o.last_nudged_at = now_utc()
    audit(db, actor, "onboarding", o.id, "nudged", f"Nudge e-mailed to {o.technician.full_name}")
    db.commit()
    _dispatch(n.id)
    return {"notification_id": n.id, "to": o.technician.full_name, "subject": subject,
            "email_enabled": get_settings().email_enabled}


def default_renewal(p: Placement, sender: str) -> tuple[str, str]:
    contact = next((c for c in p.account.contacts if c.receives_renewals), None)
    hello = f"Hi {contact.name.split()[0]}," if contact else "Hello,"
    shift = f" on the {p.shift.label} shift" if p.shift else ""
    subject = f"Renewal: {p.technician.full_name} at {p.account.name} (ends {us_date(p.end_date)})"
    body = (f"{hello}\n\n{p.technician.full_name}'s contract at {p.account.name}{shift} ends on "
            f"{us_date(p.end_date)}.\n\nWould you like to extend the assignment? Please reply with your decision "
            f"and the preferred new end date, and we will take care of the paperwork.\n\nThank you,\n{sender}")
    return subject, body


def send_renewal_request(db: Session, actor: Actor, pid: int, data: NudgeRequest) -> dict:
    p = _get(db, Placement, pid, "Placement")
    to = [c.email for c in p.account.contacts if c.receives_renewals and c.email]
    if not to:
        raise DomainError("no_contact_email", f"{p.account.name} has no contact set to receive renewal e-mails.", 422)
    if p.director and p.director.email:
        to.append(p.director.email)
    sender = actor.user.name if actor.user else "The staffing team"
    subject, body = default_renewal(p, sender)
    subject, body = data.subject or subject, data.message or body
    html = render("message.html", subject=subject, paragraphs=_paragraphs(body), action_url=None,
                  action_label=None, sender_name=sender)
    n = queue_email(db, to=to, subject=subject, html=html, kind="renewal", related_type="placement",
                    related_id=p.id, created_by_id=actor.user.id if actor.user else None)
    audit(db, actor, "placement", p.id, "renewal_requested", f"Renewal request e-mailed for {p.technician.full_name}")
    db.commit()
    if p.renewal_stage in (None, "Due"):
        set_renewal_stage(db, actor, p.id, RenewalChange(stage="Asked Customer"))
    _dispatch(n.id)
    return {"notification_id": n.id, "to": to, "subject": subject, "email_enabled": get_settings().email_enabled}
