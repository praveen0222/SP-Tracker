"""Business operations. The REST API, the assistant and the MCP server all call these functions,
so validation, permissions-by-channel and the audit trail are identical everywhere."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.rbac import Actor
from app.core.timeutil import now_utc, today, us_date
from app.domain.errors import DomainError, NotFound
from app.domain.settings import thresholds
from app.models import (
    ACTIVE_PLACEMENT_STATUSES,
    Account,
    AccountContact,
    AccountRequirement,
    CredentialType,
    Director,
    Lead,
    Note,
    Onboarding,
    Placement,
    PlacementExtension,
    PlacementHistory,
    RdoEntry,
    Requisition,
    Shift,
    Technician,
    TechnicianCredential,
)
from app.schemas import ops as s
from app.services.audit import audit


def _get(db: Session, model, ident: int, label: str):  # noqa: ANN001
    obj = db.get(model, ident)
    if obj is None:
        raise NotFound(label, ident)
    return obj


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "uq_one_active_placement_per_tech" in str(exc.orig) or "UNIQUE constraint failed: placements" in str(exc.orig):
            raise DomainError("technician_already_placed",
                              "This technician already has an active placement at another account.") from exc
        raise DomainError("integrity_error", "The change conflicts with existing data.") from exc


def _check_refs(db: Session, director_id: int | None = None, shift_id: int | None = None) -> None:
    if director_id:
        _get(db, Director, director_id, "Director")
    if shift_id:
        _get(db, Shift, shift_id, "Shift")


# ---------------------------------------------------------------- technicians
def active_placement(db: Session, technician_id: int) -> Placement | None:
    return db.scalar(select(Placement).where(Placement.technician_id == technician_id,
                                             Placement.status.in_(ACTIVE_PLACEMENT_STATUSES)))


def _ensure_credentials(db: Session, tech: Technician, account: Account | None = None) -> None:
    """Every default-required credential type (plus the account's own requirements) exists as Pending."""
    wanted = {ct.id for ct in db.scalars(select(CredentialType).where(CredentialType.active,
                                                                     CredentialType.required_by_default))}
    if account:
        wanted |= {r.credential_type_id for r in account.requirements}
    have = {c.credential_type_id for c in tech.credentials}
    for ct_id in sorted(wanted - have):
        tech.credentials.append(TechnicianCredential(credential_type_id=ct_id, status="Pending"))


def create_technician(db: Session, actor: Actor, data: s.TechnicianCreate) -> Technician:
    if data.email:
        dup = db.scalar(select(Technician).where(func.lower(Technician.email) == data.email.lower()))
        if dup:
            raise DomainError("duplicate_technician", f"A technician with this e-mail already exists: {dup.full_name}")
    _check_refs(db, shift_id=data.preferred_shift_id)
    fields = data.model_dump(exclude={"assignment"})
    if not actor.can("rates.view"):
        fields.pop("pay_rate"), fields.pop("bill_rate")
    tech = Technician(**fields)
    db.add(tech)
    db.flush()
    account = None
    a = data.assignment
    if a:
        req = _get(db, Requisition, a.requisition_id, "Requisition") if a.requisition_id else None
        account = _get(db, Account, a.account_id or req.account_id, "Account")
        if req and a.account_id and req.account_id != a.account_id:
            raise DomainError("requisition_account_mismatch", "That requisition belongs to a different account.", 422)
    _ensure_credentials(db, tech, account)
    audit(db, actor, "technician", tech.id, "created", f"Created technician {tech.full_name}")
    db.flush()
    if a and a.mode == "place":
        create_placement(db, actor, s.PlacementCreate(
            technician_id=tech.id, account_id=account.id, requisition_id=a.requisition_id,
            director_id=a.director_id, shift_id=a.shift_id, days=a.days, start_date=a.start_date,
            end_date=a.end_date, employment_type=a.employment_type), commit=False)
    elif a and a.mode == "onboard":
        create_onboarding(db, actor, s.OnboardingCreate(
            technician_id=tech.id, account_id=account.id, requisition_id=a.requisition_id,
            recruiter_id=actor.user.id if actor.user else None, start_date=a.start_date,
            employment_type=a.employment_type), commit=False)
    _commit(db)
    return tech


def update_technician(db: Session, actor: Actor, tech_id: int, data: s.TechnicianUpdate) -> Technician:
    tech = _get(db, Technician, tech_id, "Technician")
    changes = data.model_dump(exclude_unset=True)
    if not actor.can("rates.view"):
        for k in ("pay_rate", "bill_rate", "termination_reason"):
            changes.pop(k, None)
    if changes.get("workforce_status") == "Terminated" and active_placement(db, tech_id):
        raise DomainError("has_active_placement", "End the technician's active placement before terminating them.")
    _check_refs(db, shift_id=changes.get("preferred_shift_id"))
    for k, v in changes.items():
        setattr(tech, k, v)
    audit(db, actor, "technician", tech.id, "updated", f"Updated {tech.full_name}",
          {"fields": sorted(changes)})
    _commit(db)
    return tech


def update_credential(db: Session, actor: Actor, tech_id: int, cred_type_id: int,
                      data: s.CredentialUpdate) -> TechnicianCredential:
    tech = _get(db, Technician, tech_id, "Technician")
    ct = _get(db, CredentialType, cred_type_id, "Credential type")
    cred = next((c for c in tech.credentials if c.credential_type_id == cred_type_id), None)
    if cred is None:
        cred = TechnicianCredential(credential_type_id=cred_type_id)
        tech.credentials.append(cred)
    changes = data.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(cred, k, v)
    if cred.status == "Complete" and ct.expires and ct.validity_months and cred.completed_on and not cred.expires_on:
        cred.expires_on = cred.completed_on + timedelta(days=int(ct.validity_months * 30.44))
    if cred.status == "Complete":
        cred.verified_by_id = actor.user.id if actor.user else None
    audit(db, actor, "technician", tech.id, "credential_updated", f"{ct.name} → {cred.status} for {tech.full_name}")
    _commit(db)
    return cred


# ---------------------------------------------------------------- placements
ALLOWED = {
    "Inbound": {"On Site", "Terminated"},
    "On Site": {"Outgoing", "Completed", "Terminated"},
    "Outgoing": {"Completed", "Terminated"},
    "Completed": set(),
    "Terminated": set(),
}


def _history(db: Session, p: Placement, actor: Actor, *, to_status=None, to_stage="__same__", reason=None):  # noqa: ANN001
    db.add(PlacementHistory(placement_id=p.id, from_status=p.status, to_status=to_status or p.status,
                            from_stage=p.renewal_stage, to_stage=p.renewal_stage if to_stage == "__same__" else to_stage,
                            actor=actor.label, reason=reason))


def create_placement(db: Session, actor: Actor, data: s.PlacementCreate, commit: bool = True) -> Placement:
    tech = _get(db, Technician, data.technician_id, "Technician")
    if tech.workforce_status == "Terminated":
        raise DomainError("technician_terminated", f"{tech.full_name} is terminated and cannot be placed.")
    req = _get(db, Requisition, data.requisition_id, "Requisition") if data.requisition_id else None
    if req and req.status != "Open":
        raise DomainError("requisition_closed", f"Requisition #{req.id} is {req.status.lower()}.")
    account = _get(db, Account, data.account_id or req.account_id, "Account")
    if req and req.account_id != account.id:
        raise DomainError("requisition_account_mismatch", "That requisition belongs to a different account.", 422)
    if account.archived:
        raise DomainError("account_archived", f"{account.name} is archived.")
    current = active_placement(db, tech.id)
    if current:  # one technician, one account at a time
        raise DomainError("technician_already_placed",
                          f"{tech.full_name} is already placed at {current.account.name} "
                          f"({current.status}, ends {us_date(current.end_date)}). Complete or end that "
                          f"placement first.")
    _check_refs(db, data.director_id, data.shift_id)
    days_mask = s.days_to_mask(data.days) if data.days else (req.days_mask if req else 0b0011111)
    p = Placement(technician_id=tech.id, account_id=account.id, requisition_id=req.id if req else None,
                  director_id=data.director_id, shift_id=data.shift_id or (req.shift_id if req else None),
                  days_mask=days_mask, start_date=data.start_date, end_date=data.end_date,
                  employment_type=data.employment_type or (req.employment_type if req else None),
                  status="On Site" if data.start_date <= today() else "Inbound", comment=data.comment)
    if actor.can("rates.view"):
        p.pay_rate, p.bill_rate = data.pay_rate, data.bill_rate
    db.add(p)
    tech.workforce_status = "Active"
    _ensure_credentials(db, tech, account)
    db.flush()
    _history(db, p, actor, reason="created")
    if req:
        req.status, req.filled_by_technician_id = "Filled", tech.id
        audit(db, actor, "requisition", req.id, "filled", f"Requisition #{req.id} filled by {tech.full_name}")
    audit(db, actor, "placement", p.id, "created",
          f"Placed {tech.full_name} at {account.name} from {us_date(p.start_date)} ({p.status})")
    if commit:
        _commit(db)
    return p


def update_placement(db: Session, actor: Actor, pid: int, data: s.PlacementUpdate) -> Placement:
    p = _get(db, Placement, pid, "Placement")
    if p.status in ("Completed", "Terminated"):
        raise DomainError("placement_closed", "Closed placements cannot be edited.")
    ch = data.model_dump(exclude_unset=True)
    if not actor.can("rates.view"):
        ch.pop("pay_rate", None), ch.pop("bill_rate", None)
    if "start_date" in ch and p.status != "Inbound":
        raise DomainError("start_locked", "The start date can only change before the technician starts.")
    _check_refs(db, ch.get("director_id"), ch.get("shift_id"))
    if "days" in ch:
        p.days_mask = s.days_to_mask(ch.pop("days"))
    for k, v in ch.items():
        setattr(p, k, v)
    if p.end_date and p.end_date < p.start_date:
        raise DomainError("bad_dates", "End date must be on or after the start date.", 422)
    if "end_date" in ch and p.end_date and p.end_date >= today():
        p.needs_review = False
    audit(db, actor, "placement", p.id, "updated", f"Updated placement of {p.technician.full_name}",
          {"fields": sorted(ch)})
    _commit(db)
    return p


def change_status(db: Session, actor: Actor, pid: int, data: s.StatusChange) -> Placement:
    p = _get(db, Placement, pid, "Placement")
    if data.to_status not in ALLOWED[p.status]:
        allowed = ", ".join(sorted(ALLOWED[p.status])) or "none"
        raise DomainError("transition_not_allowed", f"{p.status} → {data.to_status} is not allowed. Allowed: {allowed}.")
    if data.to_status == "Terminated" and not data.reason:
        raise DomainError("reason_required", "A reason is required to terminate a placement.", 422)
    _history(db, p, actor, to_status=data.to_status,
             to_stage=None if data.to_status in ("Completed", "Terminated") else p.renewal_stage, reason=data.reason)
    old = p.status
    p.status = data.to_status
    if data.to_status in ("Completed", "Terminated"):
        p.renewal_stage, p.needs_review, p.end_reason = None, False, data.reason
        if not p.end_date or p.end_date > today():
            p.end_date = max(today(), p.start_date)
    audit(db, actor, "placement", p.id, "status_changed",
          f"{p.technician.full_name} at {p.account.name}: {old} → {p.status}", {"reason": data.reason})
    _commit(db)
    return p


def set_renewal_stage(db: Session, actor: Actor, pid: int, data: s.RenewalChange) -> Placement:
    p = _get(db, Placement, pid, "Placement")
    if p.status != "On Site":
        raise DomainError("not_on_site", "Renewals apply only to placements that are on site.")
    if data.stage == "Tech signed":
        if not data.new_end_date:
            raise DomainError("new_end_required", "Give the new contract end date for the extension.", 422)
        if p.end_date and data.new_end_date <= p.end_date:
            raise DomainError("bad_extension", "The new end date must be after the current end date.", 422)
        db.add(PlacementExtension(placement_id=p.id, old_end=p.end_date, new_end=data.new_end_date,
                                  approved_by_id=actor.user.id if actor.user else None))
        _history(db, p, actor, to_stage=None, reason=f"extended to {us_date(data.new_end_date)}")
        old_end, p.end_date, p.renewal_stage, p.needs_review = p.end_date, data.new_end_date, None, False
        audit(db, actor, "placement", p.id, "extended",
              f"Extended {p.technician.full_name} at {p.account.name}: {us_date(old_end)} → {us_date(p.end_date)}")
    elif data.stage == "Customer declined":
        _history(db, p, actor, to_status="Outgoing", to_stage="Customer declined", reason="Customer declined renewal")
        p.status, p.renewal_stage = "Outgoing", "Customer declined"
        audit(db, actor, "placement", p.id, "renewal_declined",
              f"Customer declined renewal for {p.technician.full_name} at {p.account.name}")
    else:
        _history(db, p, actor, to_stage=data.stage)
        p.renewal_stage = data.stage
        audit(db, actor, "placement", p.id, "renewal_stage", f"Renewal for {p.technician.full_name}: {data.stage}")
    _commit(db)
    return p


def create_replacement_requisition(db: Session, actor: Actor, pid: int) -> Requisition:
    p = _get(db, Placement, pid, "Placement")
    return create_requisition(db, actor, s.RequisitionCreate(
        account_id=p.account_id, req_type="Replacement", replaces_technician_id=p.technician_id,
        shift_id=p.shift_id, days=s.mask_to_days(p.days_mask), employment_type=p.employment_type,
        requested_start=p.end_date + timedelta(days=1) if p.end_date else None))


# ---------------------------------------------------------------- requisitions & pipeline
def create_requisition(db: Session, actor: Actor, data: s.RequisitionCreate) -> Requisition:
    account = _get(db, Account, data.account_id, "Account")
    _check_refs(db, shift_id=data.shift_id)
    if data.replaces_technician_id:
        _get(db, Technician, data.replaces_technician_id, "Technician")
    fields = data.model_dump(exclude={"days"})
    if not actor.can("rates.view"):
        for k in ("stipend_mi", "stipend_housing", "hourly_rate"):
            fields.pop(k)
    r = Requisition(**fields, days_mask=s.days_to_mask(data.days),
                    created_by_id=actor.user.id if actor.user else None)
    db.add(r)
    db.flush()
    audit(db, actor, "requisition", r.id, "created", f"{r.req_type} requisition for {account.name}")
    _commit(db)
    return r


def update_requisition(db: Session, actor: Actor, rid: int, data: s.RequisitionUpdate) -> Requisition:
    r = _get(db, Requisition, rid, "Requisition")
    ch = data.model_dump(exclude_unset=True)
    if not actor.can("rates.view"):
        for k in ("stipend_mi", "stipend_housing", "hourly_rate"):
            ch.pop(k, None)
    if "days" in ch:
        r.days_mask = s.days_to_mask(ch.pop("days"))
    for k, v in ch.items():
        setattr(r, k, v)
    audit(db, actor, "requisition", r.id, "updated", f"Updated requisition #{r.id}", {"fields": sorted(ch)})
    _commit(db)
    return r


def create_lead(db: Session, actor: Actor, data: s.LeadCreate) -> Lead:
    if data.requisition_id:
        _get(db, Requisition, data.requisition_id, "Requisition")
    lead = Lead(**data.model_dump(exclude={"recruiter_id"}),
                recruiter_id=data.recruiter_id or (actor.user.id if actor.user else None))
    db.add(lead)
    db.flush()
    audit(db, actor, "lead", lead.id, "created", f"Added candidate {lead.full_name} ({lead.stage})")
    _commit(db)
    return lead


def move_lead(db: Session, actor: Actor, lead_id: int, stage: str) -> Lead:
    lead = _get(db, Lead, lead_id, "Candidate")
    old = lead.stage
    lead.stage, lead.stage_changed_at = stage, now_utc()
    if stage == "Offer accepted" and not lead.technician_id:
        # Offer accepted: the candidate becomes a technician with an onboarding record for the requisition.
        tech = Technician(full_name=lead.full_name, email=lead.email, phone=lead.phone, home_city=lead.home_city,
                          home_state=lead.home_state, workforce_status="Prospect", notes=lead.note)
        db.add(tech)
        db.flush()
        req = lead.requisition
        account = req.account if req else None
        _ensure_credentials(db, tech, account)
        lead.technician_id = tech.id
        db.add(Onboarding(technician_id=tech.id, account_id=account.id if account else None,
                          requisition_id=req.id if req else None, recruiter_id=lead.recruiter_id,
                          start_date=lead.available_from, employment_type=lead.hire_type, note=lead.note))
        audit(db, actor, "technician", tech.id, "created", f"{tech.full_name} accepted the offer; onboarding started")
    audit(db, actor, "lead", lead.id, "stage_changed", f"{lead.full_name}: {old} → {stage}")
    _commit(db)
    return lead


def create_onboarding(db: Session, actor: Actor, data: s.OnboardingCreate, commit: bool = True) -> Onboarding:
    tech = _get(db, Technician, data.technician_id, "Technician")
    req = _get(db, Requisition, data.requisition_id, "Requisition") if data.requisition_id else None
    account_id = data.account_id or (req.account_id if req else None)
    if account_id:
        _get(db, Account, account_id, "Account")
    open_onb = db.scalar(select(Onboarding).where(Onboarding.technician_id == tech.id,
                                                  Onboarding.status == "Pending"))
    if open_onb and open_onb.account_id != account_id:
        raise DomainError("onboarding_in_progress",
                          f"{tech.full_name} is already onboarding for another account. Close that record first.")
    o = Onboarding(**data.model_dump(exclude={"account_id"}), account_id=account_id)
    db.add(o)
    db.flush()
    audit(db, actor, "onboarding", o.id, "created", f"Onboarding started for {tech.full_name}")
    if commit:
        _commit(db)
    return o


def update_onboarding(db: Session, actor: Actor, oid: int, data: s.OnboardingUpdate) -> Onboarding:
    o = _get(db, Onboarding, oid, "Onboarding record")
    ch = data.model_dump(exclude_unset=True)
    for k, v in ch.items():
        setattr(o, k, v)
    if o.background == o.medical == o.competency == "Clear" and o.status == "Pending":
        o.status = "Clear"
    audit(db, actor, "onboarding", o.id, "updated", f"Onboarding for {o.technician.full_name} updated",
          {"fields": sorted(ch)})
    _commit(db)
    return o


# ---------------------------------------------------------------- days off, notes
def log_days_off(db: Session, actor: Actor, data: s.RdoCreate) -> RdoEntry:
    tech = _get(db, Technician, data.technician_id, "Technician")
    p = active_placement(db, tech.id)
    overlap = db.scalar(select(RdoEntry).where(RdoEntry.technician_id == tech.id,
                                               RdoEntry.start_date <= data.end_date,
                                               RdoEntry.end_date >= data.start_date))
    if overlap:
        raise DomainError("rdo_overlap", f"{tech.full_name} already has days off logged "
                                         f"{us_date(overlap.start_date)}–{us_date(overlap.end_date)}.")
    e = RdoEntry(technician_id=tech.id, placement_id=p.id if p else None, start_date=data.start_date,
                 end_date=data.end_date, reason=data.reason, logged_by_id=actor.user.id if actor.user else None)
    db.add(e)
    db.flush()
    audit(db, actor, "technician", tech.id, "days_off",
          f"{e.days} day(s) off for {tech.full_name}: {us_date(e.start_date)}–{us_date(e.end_date)}")
    _commit(db)
    return e


def add_note(db: Session, actor: Actor, data: s.NoteCreate) -> Note:
    n = Note(entity_type=data.entity_type, entity_id=data.entity_id, body=data.body,
             author_id=actor.user.id if actor.user else None)
    db.add(n)
    audit(db, actor, data.entity_type, data.entity_id, "note_added", "Note added")
    _commit(db)
    return n


# ---------------------------------------------------------------- accounts
def save_account(db: Session, actor: Actor, data: s.AccountIn, account_id: int | None = None) -> Account:
    fields = data.model_dump(exclude={"requirement_ids"}, exclude_unset=account_id is not None)
    if account_id is None:
        acc = Account(**fields)
        db.add(acc)
        db.flush()
        action = "created"
    else:
        acc = _get(db, Account, account_id, "Account")
        for k, v in fields.items():
            setattr(acc, k, v)
        action = "updated"
    if data.requirement_ids is not None:
        for ct_id in data.requirement_ids:
            _get(db, CredentialType, ct_id, "Credential type")
        acc.requirements.clear()
        db.flush()
        acc.requirements.extend(AccountRequirement(credential_type_id=i) for i in sorted(set(data.requirement_ids)))
    audit(db, actor, "account", acc.id, f"account_{action}", f"Account {acc.name} {action}")
    _commit(db)
    return acc


def save_contact(db: Session, actor: Actor, account_id: int, data: s.ContactIn,
                 contact_id: int | None = None) -> AccountContact:
    acc = _get(db, Account, account_id, "Account")
    if contact_id is None:
        c = AccountContact(account_id=acc.id, **data.model_dump())
        db.add(c)
    else:
        c = _get(db, AccountContact, contact_id, "Contact")
        if c.account_id != acc.id:
            raise NotFound("Contact", contact_id)
        for k, v in data.model_dump().items():
            setattr(c, k, v)
    if data.is_primary:
        for other in acc.contacts:
            if other is not c:
                other.is_primary = False
    audit(db, actor, "account", acc.id, "contact_saved", f"Contact {data.name} saved")
    _commit(db)
    return c


def delete_contact(db: Session, actor: Actor, account_id: int, contact_id: int) -> None:
    c = _get(db, AccountContact, contact_id, "Contact")
    if c.account_id != account_id:
        raise NotFound("Contact", contact_id)
    db.delete(c)
    audit(db, actor, "account", account_id, "contact_deleted", f"Contact {c.name} removed")
    _commit(db)


# ---------------------------------------------------------------- nightly roll-over
def roll_statuses(db: Session, actor: Actor) -> dict[str, int]:
    """Keeps statuses true to the calendar so nobody has to remember. Idempotent."""
    t, th = today(), thresholds(db)
    grace = timedelta(days=th["past_end_grace_days"])
    out = {"started": 0, "flagged_past_end": 0, "auto_completed": 0, "renewal_due": 0}
    for p in db.scalars(select(Placement).where(Placement.status.in_(ACTIVE_PLACEMENT_STATUSES))):
        if p.status == "Inbound" and p.start_date <= t:
            _history(db, p, actor, to_status="On Site", reason="start date reached")
            p.status = "On Site"
            out["started"] += 1
        if p.end_date is None:
            continue
        if p.status in ("On Site", "Outgoing") and p.end_date < t:
            if p.status == "Outgoing" or p.end_date + grace < t:
                _history(db, p, actor, to_status="Completed", to_stage=None,
                         reason="end date passed" if p.status == "Outgoing" else "auto-completed after grace period")
                p.status, p.renewal_stage, p.needs_review = "Completed", None, False
                p.end_reason = p.end_reason or "Contract ended"
                out["auto_completed"] += 1
            elif not p.needs_review:
                p.needs_review = True
                out["flagged_past_end"] += 1
        elif p.status == "On Site" and p.renewal_stage is None and 0 <= (p.end_date - t).days <= th["warning"]:
            _history(db, p, actor, to_stage="Due", reason="entered renewal window")
            p.renewal_stage = "Due"
            out["renewal_due"] += 1
    audit(db, actor, "system", None, "roll_statuses", "Nightly status roll-over", out)
    db.commit()
    return out


def days_left(p: Placement) -> int | None:
    return (p.end_date - today()).days if p.end_date else None


def severity(days: int | None, th: dict[str, int]) -> str | None:
    if days is None:
        return None
    if days < 0:
        return "past_end"
    if days <= th["critical"]:
        return "critical"
    if days <= th["urgent"]:
        return "urgent"
    if days <= th["warning"]:
        return "warning"
    return None


def date_or_none(v: str | None) -> date | None:
    return date.fromisoformat(v) if v else None
