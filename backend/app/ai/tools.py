"""Tool registry shared by the in-app assistant and the MCP server.

Every tool declares: a Pydantic argument model (validated before anything runs), the permission it needs,
and whether it writes. Read tools return the minimal AI view of records. Write tools are never executed
directly by the model: they become a PendingAction that a person confirms (see app.ai.actions)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.serializers import (
    account_out,
    lead_out,
    onboarding_out,
    placement_out,
    requisition_out,
    technician_out,
)
from app.core.rbac import Actor
from app.core.timeutil import today, us_date
from app.domain import messaging, ops
from app.domain.alerts import dashboard
from app.domain.errors import DomainError
from app.domain.settings import thresholds
from app.models import (
    ACTIVE_PLACEMENT_STATUSES,
    Account,
    Alert,
    CredentialType,
    Director,
    Lead,
    Onboarding,
    Placement,
    RdoEntry,
    Requisition,
    Shift,
    Technician,
)
from app.schemas import ops as s

MAX_ROWS = 25


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    perm: str
    write: bool
    run: Callable[[Session, Actor, Any], Any]
    summary: Callable[[Session, Any], str] | None = None  # write tools: the sentence shown on the confirmation card


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, args: type[BaseModel] = NoArgs, perm: str = "read", write: bool = False,
         summary: Callable[[Session, Any], str] | None = None):  # noqa: ANN201
    def deco(fn: Callable) -> Callable:
        REGISTRY[name] = Tool(name, description, args, perm, write, fn, summary)
        return fn

    return deco


def _name(db: Session, model, ident: int | None, attr: str = "name") -> str:  # noqa: ANN001
    if ident is None:
        return "—"
    obj = db.get(model, ident)
    if obj is None:
        raise DomainError("not_found", f"{model.__name__} {ident} was not found", 404)
    return getattr(obj, attr)


# ===================================================================== read tools
class TechSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str | None = Field(None, description="Part of the name or city")
    status: Literal["Active", "Prospect", "Terminated"] | None = None
    state: str | None = Field(None, description="2-letter US state of the home address")
    unassigned_only: bool = Field(False, description="Only technicians without an active placement")
    limit: int = Field(10, ge=1, le=MAX_ROWS)


@tool("search_technicians", "Find technicians by name, city, state or status. Returns ids for other tools.", TechSearch)
def search_technicians(db: Session, actor: Actor, a: TechSearch) -> dict:
    q = select(Technician)
    if a.query:
        like = f"%{a.query.lower()}%"
        q = q.where(or_(func.lower(Technician.full_name).like(like), func.lower(Technician.home_city).like(like)))
    if a.status:
        q = q.where(Technician.workforce_status == a.status)
    if a.state:
        q = q.where(Technician.home_state == a.state.upper())
    if a.unassigned_only:
        placed = select(Placement.technician_id).where(Placement.status.in_(ACTIVE_PLACEMENT_STATUSES))
        q = q.where(Technician.id.not_in(placed))
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    th = thresholds(db)
    rows = db.scalars(q.order_by(Technician.full_name).limit(a.limit))
    return {"total": total, "items": [technician_out(t, actor, th, ai=True) for t in rows]}


class IdArg(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int


@tool("get_technician", "Full AI-safe profile of one technician: placement, credentials status.", IdArg)
def get_technician(db: Session, actor: Actor, a: IdArg) -> dict:
    t = db.get(Technician, a.id)
    if t is None:
        raise DomainError("not_found", f"Technician {a.id} was not found", 404)
    out = technician_out(t, actor, thresholds(db), detail=True, ai=True)
    out["recent_days_off"] = [{"from": e.start_date.isoformat(), "to": e.end_date.isoformat(), "days": e.days}
                              for e in db.scalars(select(RdoEntry).where(RdoEntry.technician_id == t.id)
                                                  .order_by(RdoEntry.start_date.desc()).limit(5))]
    return out


class PlacementSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: int | None = None
    technician_id: int | None = None
    director_id: int | None = None
    status: Literal["Inbound", "On Site", "Outgoing", "Completed", "Terminated", "active"] = "active"
    ends_within_days: int | None = Field(None, ge=0, le=365)
    renewal_stage: Literal["Due", "Asked Customer", "Customer approved", "Tech signed", "Customer declined"] | None = None
    needs_review_only: bool = False
    limit: int = Field(15, ge=1, le=MAX_ROWS)


@tool("search_placements", "Find placements (contracts) by account, technician, director, status, renewal stage "
                           "or how soon they end. Sorted by end date.", PlacementSearch)
def search_placements(db: Session, actor: Actor, a: PlacementSearch) -> dict:
    q = select(Placement)
    q = q.where(Placement.status.in_(ACTIVE_PLACEMENT_STATUSES) if a.status == "active" else Placement.status == a.status)
    for col, val in ((Placement.account_id, a.account_id), (Placement.technician_id, a.technician_id),
                     (Placement.director_id, a.director_id), (Placement.renewal_stage, a.renewal_stage)):
        if val is not None:
            q = q.where(col == val)
    if a.ends_within_days is not None:
        q = q.where(Placement.end_date.is_not(None), Placement.end_date <= today() + timedelta(days=a.ends_within_days))
    if a.needs_review_only:
        q = q.where(Placement.needs_review.is_(True))
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    th = thresholds(db)
    rows = db.scalars(q.order_by(Placement.end_date).limit(a.limit))
    return {"total": total, "items": [placement_out(p, actor, th, ai=True) for p in rows]}


@tool("get_dashboard", "Headline figures: on site, expiring by severity, open slots, fill rate, onboarding.")
def get_dashboard(db: Session, actor: Actor, a: NoArgs) -> dict:
    return dashboard(db)


class AccountSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str | None = None
    has_open_slots: bool = False
    limit: int = Field(15, ge=1, le=MAX_ROWS)


@tool("search_accounts", "Find hospital accounts by name; optionally only those with open slots.", AccountSearch)
def search_accounts(db: Session, actor: Actor, a: AccountSearch) -> dict:
    q = select(Account).where(Account.archived.is_(False))
    if a.query:
        q = q.where(func.lower(Account.name).like(f"%{a.query.lower()}%"))
    if a.has_open_slots:
        q = q.where(Account.open_slots > 0)
    rows = list(db.scalars(q.order_by(Account.name).limit(a.limit)))
    counts = dict(db.execute(select(Placement.account_id, func.count()).where(Placement.status == "On Site")
                             .group_by(Placement.account_id)).all())
    return {"items": [account_out(x, {"on_site": counts.get(x.id, 0)}, ai=True) for x in rows]}


@tool("get_account", "One account with its on-site staff, open requisitions and onboarding.", IdArg)
def get_account(db: Session, actor: Actor, a: IdArg) -> dict:
    acc = db.get(Account, a.id)
    if acc is None:
        raise DomainError("not_found", f"Account {a.id} was not found", 404)
    th = thresholds(db)
    pl = db.scalars(select(Placement).where(Placement.account_id == acc.id,
                                            Placement.status.in_(ACTIVE_PLACEMENT_STATUSES)).order_by(Placement.end_date))
    reqs = db.scalars(select(Requisition).where(Requisition.account_id == acc.id, Requisition.status == "Open"))
    onb = db.scalars(select(Onboarding).where(Onboarding.account_id == acc.id, Onboarding.status == "Pending"))
    return {**account_out(acc, ai=True), "placements": [placement_out(p, actor, th, ai=True) for p in pl],
            "open_requisitions": [requisition_out(r, actor, ai=True) for r in reqs],
            "onboarding": [onboarding_out(o, ai=True) for o in onb]}


class ReqSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["Open", "Filled", "Cancelled"] = "Open"
    account_id: int | None = None


@tool("list_requisitions", "Staffing requests (requisitions) by status and account.", ReqSearch)
def list_requisitions(db: Session, actor: Actor, a: ReqSearch) -> dict:
    q = select(Requisition).where(Requisition.status == a.status)
    if a.account_id:
        q = q.where(Requisition.account_id == a.account_id)
    return {"items": [requisition_out(r, actor, ai=True) for r in db.scalars(q.limit(MAX_ROWS))]}


class LeadSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: Literal["Contacted", "Interested", "Screened", "Offer sent", "Offer accepted", "Closed"] | None = None
    requisition_id: int | None = None


@tool("list_candidates", "Recruitment pipeline candidates by stage or requisition.", LeadSearch)
def list_candidates(db: Session, actor: Actor, a: LeadSearch) -> dict:
    q = select(Lead)
    if a.stage:
        q = q.where(Lead.stage == a.stage)
    if a.requisition_id:
        q = q.where(Lead.requisition_id == a.requisition_id)
    return {"items": [lead_out(x, ai=True) for x in db.scalars(q.order_by(Lead.stage_changed_at.desc()).limit(MAX_ROWS))]}


class OnbSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["Pending", "Clear", "Offer withdrew", "Ghosted", "Facility changed"] = "Pending"
    account_id: int | None = None


@tool("list_onboarding", "New hires in onboarding with how many of the 3 checks are clear.", OnbSearch)
def list_onboarding(db: Session, actor: Actor, a: OnbSearch) -> dict:
    q = select(Onboarding).where(Onboarding.status == a.status)
    if a.account_id:
        q = q.where(Onboarding.account_id == a.account_id)
    return {"items": [onboarding_out(o, ai=True) for o in db.scalars(q.limit(MAX_ROWS))]}


class AlertSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    severity: Literal["critical", "urgent", "warning"] | None = None
    kind: Literal["contract_expiry", "past_end", "credential_expiry", "competency_due"] | None = None


@tool("list_alerts", "Open alerts (contract expiry, past end, credential expiry, competency due).", AlertSearch)
def list_alerts(db: Session, actor: Actor, a: AlertSearch) -> dict:
    q = select(Alert).where(Alert.status == "open")
    if a.severity:
        q = q.where(Alert.severity == a.severity)
    if a.kind:
        q = q.where(Alert.kind == a.kind)
    return {"items": [{"kind": x.kind, "severity": x.severity, "title": x.title, "entity_type": x.entity_type,
                       "entity_id": x.entity_id, "due_on": x.due_on.isoformat() if x.due_on else None}
                      for x in db.scalars(q.order_by(Alert.due_on).limit(MAX_ROWS))]}


@tool("list_reference_data", "Ids and names of shifts, directors and credential types (needed to fill other tools).")
def list_reference_data(db: Session, actor: Actor, a: NoArgs) -> dict:
    return {"shifts": [{"id": x.id, "label": x.label} for x in db.scalars(select(Shift).where(Shift.active))],
            "directors": [{"id": x.id, "name": x.name} for x in db.scalars(select(Director).where(Director.active))],
            "credential_types": [{"id": x.id, "name": x.name, "expires": x.expires}
                                 for x in db.scalars(select(CredentialType).where(CredentialType.active))]}


class MatchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requisition_id: int
    limit: int = Field(5, ge=1, le=10)


def score_candidates(db: Session, req: Requisition, limit: int = 5) -> list[dict]:
    """Deterministic ranking (the AI only explains it). Available = Active/Prospect with no active placement."""
    placed = select(Placement.technician_id).where(Placement.status.in_(ACTIVE_PLACEMENT_STATUSES))
    pool = db.scalars(select(Technician).where(Technician.workforce_status.in_(("Active", "Prospect")),
                                               Technician.id.not_in(placed)))
    out = []
    for t in pool:
        score, why = 0, []
        if req.account.state and t.home_state == req.account.state:
            score += 30
            why.append(f"lives in {req.account.state}")
        elif req.employment_type == "Travel":
            score += 10
            why.append("open to travel roles")
        if req.shift_id and t.preferred_shift_id == req.shift_id:
            score += 25
            why.append("prefers this shift")
        total = len(t.credentials) or 1
        done = sum(c.status == "Complete" for c in t.credentials)
        score += round(30 * done / total)
        why.append(f"{done}/{len(t.credentials)} credentials complete")
        if t.workforce_status == "Active":
            score += 10
            why.append("already an active technician")
        out.append({"technician_id": t.id, "name": t.full_name, "home": f"{t.home_city or '—'}, {t.home_state or '—'}",
                    "score": min(score, 100), "reasons": why})
    return sorted(out, key=lambda x: -x["score"])[:limit]


@tool("find_matches", "Rank available technicians for an open requisition (location, shift, credentials).", MatchArgs)
def find_matches(db: Session, actor: Actor, a: MatchArgs) -> dict:
    req = db.get(Requisition, a.requisition_id)
    if req is None:
        raise DomainError("not_found", f"Requisition {a.requisition_id} was not found", 404)
    return {"requisition": requisition_out(req, actor, ai=True), "matches": score_candidates(db, req, a.limit)}


# ===================================================================== write tools (need confirmation)
def _tech(db: Session, i: int) -> Technician:
    t = db.get(Technician, i)
    if t is None:
        raise DomainError("not_found", f"Technician {i} was not found", 404)
    return t


def _pl(db: Session, i: int) -> Placement:
    p = db.get(Placement, i)
    if p is None:
        raise DomainError("not_found", f"Placement {i} was not found", 404)
    return p


def _sum_create_tech(db: Session, a: s.TechnicianCreate) -> str:
    text = f"Add technician {a.full_name}" + (f" ({a.home_city}, {a.home_state})" if a.home_city else "")
    if a.assignment:
        req = db.get(Requisition, a.assignment.requisition_id) if a.assignment.requisition_id else None
        acc = _name(db, Account, a.assignment.account_id or (req.account_id if req else None))
        verb = "and place at" if a.assignment.mode == "place" else "and start onboarding for"
        text += f" {verb} {acc}" + (f" (requisition #{req.id})" if req else "")
        if a.assignment.start_date:
            text += f" from {us_date(a.assignment.start_date)}"
    return text


@tool("create_technician", "Add a technician. Optionally link to an account/requisition: assignment.mode='place' "
                           "creates the placement, 'onboard' starts onboarding checks.", s.TechnicianCreate,
      perm="ops.write", write=True, summary=_sum_create_tech)
def create_technician(db: Session, actor: Actor, a: s.TechnicianCreate) -> dict:
    t = ops.create_technician(db, actor, a)
    return {"technician_id": t.id, "link": f"/technicians/{t.id}"}


class TechUpdateArgs(s.TechnicianUpdate):
    technician_id: int


@tool("update_technician", "Change a technician's details or status.", TechUpdateArgs, perm="ops.write", write=True,
      summary=lambda db, a: f"Update {_tech(db, a.technician_id).full_name}: "
                            + ", ".join(k for k in a.model_dump(exclude_unset=True) if k != "technician_id"))
def update_technician(db: Session, actor: Actor, a: TechUpdateArgs) -> dict:
    t = ops.update_technician(db, actor, a.technician_id, s.TechnicianUpdate(**a.model_dump(exclude={"technician_id"},
                                                                                         exclude_unset=True)))
    return {"technician_id": t.id, "link": f"/technicians/{t.id}"}


def _sum_place(db: Session, a: s.PlacementCreate) -> str:
    t = _tech(db, a.technician_id)
    cur = ops.active_placement(db, t.id)
    if cur:  # fail early, before a confirmation card is shown
        raise DomainError("technician_already_placed", f"{t.full_name} is already placed at {cur.account.name} "
                                                       f"until {us_date(cur.end_date)}.")
    req = db.get(Requisition, a.requisition_id) if a.requisition_id else None
    acc = _name(db, Account, a.account_id or (req.account_id if req else None))
    return (f"Place {t.full_name} at {acc} from {us_date(a.start_date)}"
            + (f" to {us_date(a.end_date)}" if a.end_date else "") + (f" (fills requisition #{req.id})" if req else ""))


@tool("create_placement", "Place a technician at an account. A technician can only have one active placement.",
      s.PlacementCreate, perm="ops.write", write=True, summary=_sum_place)
def create_placement(db: Session, actor: Actor, a: s.PlacementCreate) -> dict:
    p = ops.create_placement(db, actor, a)
    return {"placement_id": p.id, "status": p.status, "link": f"/placements?focus={p.id}"}


class StatusArgs(s.StatusChange):
    placement_id: int


def _sum_status(db: Session, a: StatusArgs) -> str:
    p = _pl(db, a.placement_id)
    if a.to_status not in ops.ALLOWED[p.status]:
        raise DomainError("transition_not_allowed", f"{p.status} → {a.to_status} is not allowed.")
    return f"Change {p.technician.full_name} at {p.account.name}: {p.status} → {a.to_status}" + (
        f" (reason: {a.reason})" if a.reason else "")


@tool("change_placement_status", "Move a placement to Outgoing, Completed or Terminated (reason needed).", StatusArgs,
      perm="ops.write", write=True, summary=_sum_status)
def change_placement_status(db: Session, actor: Actor, a: StatusArgs) -> dict:
    p = ops.change_status(db, actor, a.placement_id, s.StatusChange(to_status=a.to_status, reason=a.reason))
    return {"placement_id": p.id, "status": p.status}


class RenewalArgs(s.RenewalChange):
    placement_id: int


def _sum_renewal(db: Session, a: RenewalArgs) -> str:
    p = _pl(db, a.placement_id)
    if a.stage == "Tech signed":
        return f"Extend {p.technician.full_name} at {p.account.name} to {us_date(a.new_end_date)}"
    return f"Renewal for {p.technician.full_name} at {p.account.name}: {p.renewal_stage or 'none'} → {a.stage}"


@tool("set_renewal_stage", "Move a renewal forward. 'Tech signed' needs new_end_date and extends the contract; "
                           "'Customer declined' makes the placement Outgoing.", RenewalArgs,
      perm="renewal.decide", write=True, summary=_sum_renewal)
def set_renewal_stage(db: Session, actor: Actor, a: RenewalArgs) -> dict:
    p = ops.set_renewal_stage(db, actor, a.placement_id, s.RenewalChange(stage=a.stage, new_end_date=a.new_end_date))
    return {"placement_id": p.id, "status": p.status, "renewal_stage": p.renewal_stage,
            "end_date": p.end_date.isoformat() if p.end_date else None}


@tool("create_requisition", "Raise a staffing request for an account.", s.RequisitionCreate, perm="ops.write",
      write=True, summary=lambda db, a: f"New {a.req_type.lower()} requisition for {_name(db, Account, a.account_id)}"
                                        + (f" starting {us_date(a.requested_start)}" if a.requested_start else ""))
def create_requisition(db: Session, actor: Actor, a: s.RequisitionCreate) -> dict:
    r = ops.create_requisition(db, actor, a)
    return {"requisition_id": r.id, "link": "/requisitions"}


class PidArg(BaseModel):
    model_config = ConfigDict(extra="forbid")
    placement_id: int


@tool("create_replacement_requisition", "Create a replacement requisition pre-filled from a placement.", PidArg,
      perm="ops.write", write=True,
      summary=lambda db, a: f"Create a replacement requisition for {_pl(db, a.placement_id).technician.full_name} "
                            f"at {_pl(db, a.placement_id).account.name}")
def create_replacement_requisition(db: Session, actor: Actor, a: PidArg) -> dict:
    r = ops.create_replacement_requisition(db, actor, a.placement_id)
    return {"requisition_id": r.id}


@tool("add_candidate", "Add a candidate (lead) to the recruitment pipeline.", s.LeadCreate, perm="ops.write",
      write=True, summary=lambda db, a: f"Add candidate {a.full_name} at stage {a.stage}")
def add_candidate(db: Session, actor: Actor, a: s.LeadCreate) -> dict:
    lead = ops.create_lead(db, actor, a)
    return {"lead_id": lead.id}


class MoveLeadArgs(s.LeadStageChange):
    lead_id: int


@tool("move_candidate", "Change a candidate's stage. 'Offer accepted' creates the technician and onboarding.",
      MoveLeadArgs, perm="ops.write", write=True,
      summary=lambda db, a: f"Move candidate {_name(db, Lead, a.lead_id, 'full_name')} to {a.stage}")
def move_candidate(db: Session, actor: Actor, a: MoveLeadArgs) -> dict:
    lead = ops.move_lead(db, actor, a.lead_id, a.stage)
    return {"lead_id": lead.id, "technician_id": lead.technician_id}


@tool("start_onboarding", "Start onboarding checks for a technician for an account/requisition.", s.OnboardingCreate,
      perm="ops.write", write=True,
      summary=lambda db, a: f"Start onboarding for {_tech(db, a.technician_id).full_name}")
def start_onboarding(db: Session, actor: Actor, a: s.OnboardingCreate) -> dict:
    o = ops.create_onboarding(db, actor, a)
    return {"onboarding_id": o.id}


class OnbUpdateArgs(s.OnboardingUpdate):
    onboarding_id: int


@tool("update_onboarding", "Update onboarding check statuses (background, medical, competency) or outcome.",
      OnbUpdateArgs, perm="ops.write", write=True,
      summary=lambda db, a: "Update onboarding: " + ", ".join(
          f"{k} → {v}" for k, v in a.model_dump(exclude_unset=True).items() if k != "onboarding_id"))
def update_onboarding(db: Session, actor: Actor, a: OnbUpdateArgs) -> dict:
    o = ops.update_onboarding(db, actor, a.onboarding_id,
                              s.OnboardingUpdate(**a.model_dump(exclude={"onboarding_id"}, exclude_unset=True)))
    return {"onboarding_id": o.id, "status": o.status}


class NudgeArgs(s.NudgeRequest):
    onboarding_id: int


@tool("nudge_new_hire", "E-mail a reminder to a new hire about their open onboarding checks.", NudgeArgs,
      perm="notify.send", write=True,
      summary=lambda db, a: f"E-mail a reminder to {db.get(Onboarding, a.onboarding_id).technician.full_name}"
      if db.get(Onboarding, a.onboarding_id) else "E-mail a reminder")
def nudge_new_hire(db: Session, actor: Actor, a: NudgeArgs) -> dict:
    return messaging.nudge_onboarding(db, actor, a.onboarding_id, s.NudgeRequest(subject=a.subject, message=a.message))


class RenewalMailArgs(s.NudgeRequest):
    placement_id: int


@tool("send_renewal_request", "E-mail the hospital contact (cc director) asking whether to extend a contract.",
      RenewalMailArgs, perm="notify.send", write=True,
      summary=lambda db, a: f"E-mail {_pl(db, a.placement_id).account.name} about renewing "
                            f"{_pl(db, a.placement_id).technician.full_name}")
def send_renewal_request(db: Session, actor: Actor, a: RenewalMailArgs) -> dict:
    return messaging.send_renewal_request(db, actor, a.placement_id, s.NudgeRequest(subject=a.subject, message=a.message))


@tool("log_days_off", "Record days off (RDO) for a technician.", s.RdoCreate, perm="ops.write", write=True,
      summary=lambda db, a: f"Log days off for {_tech(db, a.technician_id).full_name}: "
                            f"{us_date(a.start_date)}–{us_date(a.end_date)}")
def log_days_off(db: Session, actor: Actor, a: s.RdoCreate) -> dict:
    e = ops.log_days_off(db, actor, a)
    return {"rdo_id": e.id, "days": e.days}


def _sum_note(db: Session, a: s.NoteCreate) -> str:
    """Names the record (and checks it exists) so the confirmation card is unambiguous."""
    model, attr = {"technician": (Technician, "full_name"), "account": (Account, "name"), "lead": (Lead, "full_name"),
                   "placement": (Placement, None), "requisition": (Requisition, None)}[a.entity_type]
    obj = db.get(model, a.entity_id)
    if obj is None:
        raise DomainError("not_found", f"{a.entity_type.capitalize()} {a.entity_id} was not found", 404)
    label = getattr(obj, attr) if attr else (f"{obj.technician.full_name} at {obj.account.name}" if a.entity_type == "placement"
                                             else f"requisition #{obj.id} ({obj.account.name})")
    body = a.body if len(a.body) <= 80 else a.body[:77] + "..."
    return f'Add a note to {label}: "{body}"'


@tool("add_note", "Add a note to a technician, placement, account, requisition or candidate.", s.NoteCreate,
      perm="ops.write", write=True, summary=lambda db, a: _sum_note(db, a))
def add_note(db: Session, actor: Actor, a: s.NoteCreate) -> dict:
    n = ops.add_note(db, actor, a)
    return {"note_id": n.id}


class CredArgs(s.CredentialUpdate):
    technician_id: int
    credential_type_id: int


@tool("update_credential", "Set a technician's credential status/dates (e.g. CRCST completed, expiry).", CredArgs,
      perm="ops.write", write=True,
      summary=lambda db, a: f"Update {_name(db, CredentialType, a.credential_type_id)} for "
                            f"{_tech(db, a.technician_id).full_name}")
def update_credential(db: Session, actor: Actor, a: CredArgs) -> dict:
    c = ops.update_credential(db, actor, a.technician_id, a.credential_type_id,
                              s.CredentialUpdate(**a.model_dump(exclude={"technician_id", "credential_type_id"},
                                                                exclude_unset=True)))
    return {"status": c.status}


@tool("send_notifier_report", "Send the combined staffing report e-mail now (admin only).", NoArgs,
      perm="report.send", write=True, summary=lambda db, a: "Send the combined staffing report e-mail now")
def send_notifier_report(db: Session, actor: Actor, a: NoArgs) -> dict:
    from app.services.notifier import send_report

    return send_report(db, actor, trigger="assistant")


# ===================================================================== helpers for the model / MCP
def _inline_refs(schema: dict) -> dict:
    defs = schema.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].split("/")[-1]])
            return {k: walk(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


def openai_tools(actor: Actor) -> list[dict]:
    """Only the tools this user's role may use are shown to the model."""
    out = []
    for t in REGISTRY.values():
        if actor.can(t.perm):
            desc = t.description + (" Requires the user's confirmation before it takes effect." if t.write else "")
            out.append({"type": "function", "function": {"name": t.name, "description": desc,
                                                         "parameters": _inline_refs(t.args.model_json_schema())}})
    return out


def tool_catalog(actor: Actor) -> list[tuple[str, str, bool]]:
    return [(t.name, t.description, t.write) for t in REGISTRY.values() if actor.can(t.perm)]
