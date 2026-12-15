"""Accounts (+contacts), requisitions, recruitment pipeline (leads) and onboarding."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.tools import score_candidates
from app.api.serializers import account_out, lead_out, onboarding_out, placement_out, requisition_out
from app.api.v1.common import like, page
from app.core.deps import require
from app.core.rbac import Actor
from app.db.session import get_db
from app.domain import messaging, ops
from app.domain.errors import NotFound
from app.domain.settings import thresholds
from app.models import ACTIVE_PLACEMENT_STATUSES, Account, Lead, Onboarding, Placement, Requisition
from app.schemas import ops as s

router = APIRouter()
READ, WRITE, NOTIFY = require("read"), require("ops.write"), require("notify.send")


def _counts(db: Session) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for acc_id, status, n in db.execute(select(Placement.account_id, Placement.status, func.count())
                                        .where(Placement.status.in_(ACTIVE_PLACEMENT_STATUSES))
                                        .group_by(Placement.account_id, Placement.status)):
        out.setdefault(acc_id, {"on_site": 0, "inbound": 0, "outgoing": 0})[status.lower().replace(" ", "_")] = n
    return out


# ------------------------------------------------------------------ accounts
@router.get("/accounts", tags=["accounts"])
def list_accounts(q: str | None = None, state: str | None = None, include_archived: bool = False,
                  limit: int = 100, offset: int = 0, actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    stmt = select(Account)
    if not include_archived:
        stmt = stmt.where(Account.archived.is_(False))
    if q:
        stmt = stmt.where(func.lower(Account.name).like(like(q)))
    if state:
        stmt = stmt.where(Account.state == state.upper())
    counts = _counts(db)
    empty = {"on_site": 0, "inbound": 0, "outgoing": 0}
    return page(db, stmt.order_by(Account.name), limit, offset, lambda a: account_out(a, counts.get(a.id, empty)))


@router.post("/accounts", status_code=201, tags=["accounts"])
def create_account(data: s.AccountIn, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    return account_out(ops.save_account(db, actor, data))


def _account(db: Session, aid: int) -> Account:
    a = db.get(Account, aid)
    if a is None:
        raise NotFound("Account", aid)
    return a


@router.get("/accounts/{aid}", tags=["accounts"])
def get_account(aid: int, actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    a = _account(db, aid)
    th = thresholds(db)
    out = account_out(a, _counts(db).get(a.id, {"on_site": 0, "inbound": 0, "outgoing": 0}))
    out["placements"] = [placement_out(p, actor, th) for p in db.scalars(
        select(Placement).where(Placement.account_id == aid, Placement.status.in_(ACTIVE_PLACEMENT_STATUSES))
        .order_by(Placement.end_date))]
    out["requisitions"] = [requisition_out(r, actor) for r in db.scalars(
        select(Requisition).where(Requisition.account_id == aid, Requisition.status == "Open"))]
    out["onboarding"] = [onboarding_out(o) for o in db.scalars(
        select(Onboarding).where(Onboarding.account_id == aid, Onboarding.status == "Pending"))]
    return out


@router.patch("/accounts/{aid}", tags=["accounts"])
def update_account(aid: int, data: s.AccountIn, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    return account_out(ops.save_account(db, actor, data, aid))


@router.post("/accounts/{aid}/contacts", status_code=201, tags=["accounts"])
def add_contact(aid: int, data: s.ContactIn, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    c = ops.save_contact(db, actor, aid, data)
    return {"id": c.id}


@router.put("/accounts/{aid}/contacts/{cid}", tags=["accounts"])
def update_contact(aid: int, cid: int, data: s.ContactIn, actor: Actor = Depends(WRITE),
                   db: Session = Depends(get_db)) -> dict:
    ops.save_contact(db, actor, aid, data, cid)
    return {"id": cid}


@router.delete("/accounts/{aid}/contacts/{cid}", status_code=204, tags=["accounts"])
def delete_contact(aid: int, cid: int, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> None:
    ops.delete_contact(db, actor, aid, cid)


# ------------------------------------------------------------------ requisitions
@router.get("/requisitions", tags=["requisitions"])
def list_requisitions(status: str | None = "Open", account_id: int | None = None, limit: int = 100, offset: int = 0,
                      actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    stmt = select(Requisition)
    if status:
        stmt = stmt.where(Requisition.status == status)
    if account_id:
        stmt = stmt.where(Requisition.account_id == account_id)
    return page(db, stmt.order_by(Requisition.requested_start.is_(None), Requisition.requested_start), limit, offset,
                lambda r: requisition_out(r, actor))


@router.post("/requisitions", status_code=201, tags=["requisitions"])
def create_requisition(data: s.RequisitionCreate, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    return requisition_out(ops.create_requisition(db, actor, data), actor)


@router.patch("/requisitions/{rid}", tags=["requisitions"])
def update_requisition(rid: int, data: s.RequisitionUpdate, actor: Actor = Depends(WRITE),
                       db: Session = Depends(get_db)) -> dict:
    return requisition_out(ops.update_requisition(db, actor, rid, data), actor)


@router.get("/requisitions/{rid}/matches", tags=["requisitions"])
def requisition_matches(rid: int, limit: int = 10, actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    r = db.get(Requisition, rid)
    if r is None:
        raise NotFound("Requisition", rid)
    return {"requisition": requisition_out(r, actor), "matches": score_candidates(db, r, min(limit, 25))}


# ------------------------------------------------------------------ pipeline
@router.get("/leads", tags=["pipeline"])
def list_leads(stage: str | None = None, requisition_id: int | None = None, q: str | None = None,
               actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    stmt = select(Lead)
    if stage:
        stmt = stmt.where(Lead.stage == stage)
    else:
        stmt = stmt.where(Lead.stage != "Closed")
    if requisition_id:
        stmt = stmt.where(Lead.requisition_id == requisition_id)
    if q:
        stmt = stmt.where(func.lower(Lead.full_name).like(like(q)))
    return page(db, stmt.order_by(Lead.stage_changed_at.desc()), 200, 0, lead_out)


@router.post("/leads", status_code=201, tags=["pipeline"])
def create_lead(data: s.LeadCreate, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    return lead_out(ops.create_lead(db, actor, data))


@router.post("/leads/{lid}/stage", tags=["pipeline"])
def move_lead(lid: int, data: s.LeadStageChange, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    return lead_out(ops.move_lead(db, actor, lid, data.stage))


# ------------------------------------------------------------------ onboarding
@router.get("/onboarding", tags=["onboarding"])
def list_onboarding(status: str = "Pending", account_id: int | None = None,
                    actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    stmt = select(Onboarding).where(Onboarding.status == status)
    if account_id:
        stmt = stmt.where(Onboarding.account_id == account_id)
    return page(db, stmt.order_by(Onboarding.start_date.is_(None), Onboarding.start_date), 200, 0, onboarding_out)


@router.post("/onboarding", status_code=201, tags=["onboarding"])
def create_onboarding(data: s.OnboardingCreate, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    return onboarding_out(ops.create_onboarding(db, actor, data))


@router.patch("/onboarding/{oid}", tags=["onboarding"])
def update_onboarding(oid: int, data: s.OnboardingUpdate, actor: Actor = Depends(WRITE),
                      db: Session = Depends(get_db)) -> dict:
    return onboarding_out(ops.update_onboarding(db, actor, oid, data))


@router.get("/onboarding/{oid}/nudge", tags=["onboarding"])
def nudge_draft(oid: int, actor: Actor = Depends(NOTIFY), db: Session = Depends(get_db)) -> dict:
    o = db.get(Onboarding, oid)
    if o is None:
        raise NotFound("Onboarding", oid)
    subject, body = messaging.default_nudge(o, actor.user.name)
    return {"subject": subject, "message": body, "to": [o.technician.email] if o.technician.email else []}


@router.post("/onboarding/{oid}/nudge", tags=["onboarding"])
def nudge(oid: int, data: s.NudgeRequest, actor: Actor = Depends(NOTIFY), db: Session = Depends(get_db)) -> dict:
    return messaging.nudge_onboarding(db, actor, oid, data)
