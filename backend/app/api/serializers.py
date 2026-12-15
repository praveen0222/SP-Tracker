"""Record → JSON with field-level masking.
`ai=True` produces the minimal view given to the language model: no contact details, no rates,
no termination reasons, no screening detail (only counts)."""
from __future__ import annotations

from app.core.rbac import Actor
from app.domain.ops import days_left, severity
from app.models import (
    Account,
    Lead,
    Onboarding,
    Placement,
    RdoEntry,
    Requisition,
    Shift,
    Technician,
    TechnicianCredential,
    User,
)
from app.schemas.ops import mask_to_days


def _num(v):  # noqa: ANN001
    return float(v) if v is not None else None


def shift_out(sh: Shift | None) -> dict | None:
    return {"id": sh.id, "label": sh.label, "start_time": sh.start_time, "end_time": sh.end_time} if sh else None


def placement_out(p: Placement, actor: Actor, th: dict, ai: bool = False) -> dict:
    d = days_left(p)
    out = {
        "id": p.id, "technician": {"id": p.technician_id, "name": p.technician.full_name},
        "account": {"id": p.account_id, "name": p.account.name},
        "director": {"id": p.director.id, "name": p.director.name} if p.director else None,
        "shift": shift_out(p.shift), "days": mask_to_days(p.days_mask),
        "start_date": p.start_date.isoformat(), "end_date": p.end_date.isoformat() if p.end_date else None,
        "days_left": d, "severity": "past_end" if p.needs_review else severity(d, th),
        "status": p.status, "renewal_stage": p.renewal_stage, "needs_review": p.needs_review,
        "employment_type": p.employment_type, "requisition_id": p.requisition_id,
    }
    if not ai:
        out["comment"] = p.comment
        if actor.can("rates.view"):
            out.update(pay_rate=_num(p.pay_rate), bill_rate=_num(p.bill_rate), end_reason=p.end_reason)
    return out


def credential_out(c: TechnicianCredential) -> dict:
    return {"credential_type_id": c.credential_type_id, "name": c.credential_type.name,
            "expires": c.credential_type.expires, "status": c.status,
            "completed_on": c.completed_on.isoformat() if c.completed_on else None,
            "expires_on": c.expires_on.isoformat() if c.expires_on else None,
            "number": c.number, "document_id": c.document_id}


def technician_out(t: Technician, actor: Actor, th: dict, detail: bool = False, ai: bool = False) -> dict:
    current = next((p for p in t.placements if p.status in ("Inbound", "On Site", "Outgoing")), None)
    done = sum(c.status == "Complete" for c in t.credentials)
    out = {
        "id": t.id, "full_name": t.full_name, "home_city": t.home_city, "home_state": t.home_state,
        "workforce_status": t.workforce_status, "travel_radius_miles": t.travel_radius_miles,
        "preferred_shift": shift_out(t.preferred_shift),
        "credentials_complete": done, "credentials_total": len(t.credentials),
        "current_placement": placement_out(current, actor, th, ai=ai) if current else None,
    }
    if not ai:
        out.update(email=t.email, phone=t.phone)
    if detail and not ai:
        out.update(notes=t.notes, credentials=[credential_out(c) for c in t.credentials],
                   annual_competency_due=t.annual_competency_due.isoformat() if t.annual_competency_due else None,
                   new_hire_competency_on=t.new_hire_competency_on.isoformat() if t.new_hire_competency_on else None)
        if actor.can("rates.view"):
            out.update(pay_rate=_num(t.pay_rate), bill_rate=_num(t.bill_rate), termination_reason=t.termination_reason)
    elif detail and ai:
        out["credentials"] = [{"name": c.credential_type.name, "status": c.status,
                               "expires_on": c.expires_on.isoformat() if c.expires_on else None}
                              for c in t.credentials]
    return out


def account_out(a: Account, counts: dict | None = None, ai: bool = False) -> dict:
    primary = next((c for c in a.contacts if c.is_primary), a.contacts[0] if a.contacts else None)
    out = {"id": a.id, "name": a.name, "city": a.city, "state": a.state, "target_headcount": a.target_headcount,
           "open_slots": a.open_slots, "archived": a.archived, **(counts or {})}
    if not ai:
        out.update(address=a.address, zip=a.zip, phone=a.phone, notes=a.notes,
                   facility_deadline=a.facility_deadline.isoformat() if a.facility_deadline else None,
                   primary_contact={"name": primary.name, "email": primary.email, "phone": primary.phone}
                   if primary else None,
                   contacts=[{"id": c.id, "name": c.name, "title": c.title, "email": c.email, "phone": c.phone,
                              "is_primary": c.is_primary, "receives_renewals": c.receives_renewals}
                             for c in a.contacts],
                   requirement_ids=[r.credential_type_id for r in a.requirements])
    else:
        out["primary_contact"] = primary.name if primary else None
    return out


def requisition_out(r: Requisition, actor: Actor, ai: bool = False) -> dict:
    out = {"id": r.id, "account": {"id": r.account_id, "name": r.account.name}, "req_type": r.req_type,
           "replaces": {"id": r.replaces.id, "name": r.replaces.full_name} if r.replaces else None,
           "shift": shift_out(r.shift), "days": mask_to_days(r.days_mask), "weekend": r.weekend,
           "on_call": r.on_call, "scheduling_notes": r.scheduling_notes, "employment_type": r.employment_type,
           "requested_start": r.requested_start.isoformat() if r.requested_start else None, "status": r.status,
           "filled_by": {"id": r.filled_by.id, "name": r.filled_by.full_name} if r.filled_by else None}
    if not ai and actor.can("rates.view"):
        out.update(stipend_mi=_num(r.stipend_mi), stipend_housing=_num(r.stipend_housing),
                   hourly_rate=_num(r.hourly_rate))
    return out


def lead_out(lead: Lead, ai: bool = False) -> dict:
    out = {"id": lead.id, "full_name": lead.full_name, "home_city": lead.home_city, "home_state": lead.home_state,
           "stage": lead.stage, "stage_changed_at": lead.stage_changed_at.isoformat(), "hire_type": lead.hire_type,
           "source": lead.source, "recruiter": lead.recruiter.name if lead.recruiter else None,
           "requisition": {"id": lead.requisition.id, "account": lead.requisition.account.name}
           if lead.requisition else None, "technician_id": lead.technician_id,
           "available_from": lead.available_from.isoformat() if lead.available_from else None}
    if not ai:
        out.update(phone=lead.phone, email=lead.email, note=lead.note,
                   available_until=lead.available_until.isoformat() if lead.available_until else None)
    return out


def onboarding_out(o: Onboarding, ai: bool = False) -> dict:
    checks = {"background": o.background, "medical": o.medical, "competency": o.competency}
    out = {"id": o.id, "technician": {"id": o.technician_id, "name": o.technician.full_name},
           "account": {"id": o.account.id, "name": o.account.name} if o.account else None,
           "requisition_id": o.requisition_id, "recruiter": o.recruiter.name if o.recruiter else None,
           "start_date": o.start_date.isoformat() if o.start_date else None, "status": o.status,
           "employment_type": o.employment_type, "checks_clear": sum(v == "Clear" for v in checks.values()),
           "last_nudged_at": o.last_nudged_at.isoformat() if o.last_nudged_at else None}
    if not ai:
        out.update(checks, scheduled_on=o.scheduled_on.isoformat() if o.scheduled_on else None, note=o.note)
    return out


def rdo_out(e: RdoEntry) -> dict:
    return {"id": e.id, "technician": {"id": e.technician_id, "name": e.technician.full_name},
            "account": e.placement.account.name if e.placement else None,
            "start_date": e.start_date.isoformat(), "end_date": e.end_date.isoformat(), "days": e.days,
            "reason": e.reason}


def user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "is_active": u.is_active,
            "sso_linked": bool(u.entra_oid), "director_id": u.director_id, "preferences": u.preferences or {}}
