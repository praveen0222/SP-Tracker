"""Alerts (contract expiry, past end, credential expiry, competency due) and dashboard figures."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.timeutil import now_utc, today, us_date
from app.domain.ops import days_left, severity
from app.domain.settings import thresholds
from app.models import (
    ACTIVE_PLACEMENT_STATUSES,
    Account,
    Alert,
    CredentialType,
    Onboarding,
    Placement,
    Requisition,
    Technician,
    TechnicianCredential,
)


def _wanted_alerts(db: Session) -> dict[tuple[str, str, int], dict]:
    t, th = today(), thresholds(db)
    want: dict[tuple[str, str, int], dict] = {}
    for p in db.scalars(select(Placement).where(Placement.status.in_(("On Site", "Outgoing")))):
        d = days_left(p)
        sev = severity(d, th)
        if sev == "past_end" or p.needs_review:
            want[("past_end", "placement", p.id)] = dict(
                severity="urgent", due_on=p.end_date,
                title=f"{p.technician.full_name} at {p.account.name}: end date {us_date(p.end_date)} passed")
        elif sev and p.status == "On Site":
            want[("contract_expiry", "placement", p.id)] = dict(
                severity=sev, due_on=p.end_date,
                title=f"{p.technician.full_name} at {p.account.name} ends in {d} day(s)")
    horizon = t + timedelta(days=th["competency_warning"])
    q = (select(TechnicianCredential).join(CredentialType).join(Technician)
         .where(TechnicianCredential.expires_on.is_not(None), TechnicianCredential.expires_on <= horizon,
                Technician.workforce_status == "Active"))
    for c in db.scalars(q):
        d = (c.expires_on - t).days
        sev = "critical" if d < 0 else "urgent" if d <= th["competency_urgent"] else "warning"
        want[("credential_expiry", "credential", c.id)] = dict(
            severity=sev, due_on=c.expires_on,
            title=f"{c.credential_type.name} for {c.technician.full_name} "
                  f"{'expired' if d < 0 else 'expires'} {us_date(c.expires_on)}")
    for tech in db.scalars(select(Technician).where(Technician.annual_competency_due.is_not(None),
                                                   Technician.annual_competency_due <= horizon,
                                                   Technician.workforce_status == "Active")):
        d = (tech.annual_competency_due - t).days
        want[("competency_due", "technician", tech.id)] = dict(
            severity="urgent" if d <= th["competency_urgent"] else "warning", due_on=tech.annual_competency_due,
            title=f"Annual competency for {tech.full_name} due {us_date(tech.annual_competency_due)}")
    return want


def refresh_alerts(db: Session) -> dict[str, int]:
    want = _wanted_alerts(db)
    existing = {(a.kind, a.entity_type, a.entity_id): a for a in db.scalars(select(Alert))}
    created = resolved = 0
    for key, val in want.items():
        a = existing.get(key)
        if a is None:
            db.add(Alert(kind=key[0], entity_type=key[1], entity_id=key[2], **val))
            created += 1
        else:
            a.severity, a.title, a.due_on = val["severity"], val["title"], val["due_on"]
            if a.status != "open":
                a.status, a.resolved_at = "open", None
    for key, a in existing.items():
        if key not in want and a.status == "open":
            a.status, a.resolved_at = "resolved", now_utc()
            resolved += 1
    db.commit()
    return {"open": len(want), "created": created, "resolved": resolved}


def dashboard(db: Session) -> dict:
    t, th = today(), thresholds(db)
    active = list(db.scalars(select(Placement).where(Placement.status.in_(ACTIVE_PLACEMENT_STATUSES))))
    on_site = [p for p in active if p.status == "On Site"]
    buckets = {"critical": 0, "urgent": 0, "warning": 0, "past_end": 0}
    for p in on_site:
        sev = "past_end" if p.needs_review else severity(days_left(p), th)
        if sev:
            buckets[sev] += 1
    placed_ids = {p.technician_id for p in active}
    active_techs = db.scalar(select(func.count()).select_from(Technician)
                             .where(Technician.workforce_status == "Active")) or 0
    unassigned = active_techs - len({p.technician_id for p in active if p.technician.workforce_status == "Active"})
    target = db.scalar(select(func.sum(Account.target_headcount)).where(Account.archived.is_(False))) or 0
    open_slots = db.scalar(select(func.sum(Account.open_slots)).where(Account.archived.is_(False))) or 0
    by_month: dict[str, int] = {}
    for p in on_site:
        if p.end_date and p.end_date >= t:
            k = p.end_date.strftime("%Y-%m")
            by_month[k] = by_month.get(k, 0) + 1
    hospitals = len({p.account_id for p in on_site})
    return {
        "on_site": len(on_site),
        "inbound": sum(p.status == "Inbound" for p in active),
        "outgoing": sum(p.status == "Outgoing" for p in active),
        "hospitals": hospitals,
        "expiring": buckets,
        "unassigned": max(unassigned, 0),
        "placed_technicians": len(placed_ids),
        "open_slots": int(open_slots),
        "fill_rate": round(100 * (target - open_slots) / target) if target else None,
        "open_requisitions": db.scalar(select(func.count()).select_from(Requisition)
                                       .where(Requisition.status == "Open")) or 0,
        "onboarding": db.scalar(select(func.count()).select_from(Onboarding)
                                .where(Onboarding.status == "Pending")) or 0,
        "open_alerts": db.scalar(select(func.count()).select_from(Alert).where(Alert.status == "open")) or 0,
        "ending_by_month": [{"month": k, "count": v} for k, v in sorted(by_month.items())[:6]],
        "thresholds": th,
    }
