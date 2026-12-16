"""Dashboard, technicians, placements, renewals, days off, notes, alerts, activity."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.serializers import credential_out, placement_out, rdo_out, technician_out
from app.api.v1.common import like, page
from app.core.deps import require
from app.core.rbac import Actor
from app.core.timeutil import today
from app.db.session import get_db
from app.domain import messaging, ops
from app.domain.alerts import dashboard
from app.domain.errors import NotFound
from app.domain.settings import thresholds
from app.models import (
    ACTIVE_PLACEMENT_STATUSES,
    Alert,
    AuditLog,
    Note,
    Placement,
    PlacementExtension,
    PlacementHistory,
    RdoEntry,
    Technician,
    User,
)
from app.schemas import ops as s

router = APIRouter()
READ, WRITE, RENEW, NOTIFY = require("read"), require("ops.write"), require("renewal.decide"), require("notify.send")


@router.get("/dashboard", tags=["dashboard"])
def get_dashboard(actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    return dashboard(db)


# ------------------------------------------------------------------ technicians
@router.get("/technicians", tags=["technicians"])
def list_technicians(q: str | None = None, status: str | None = None, state: str | None = None,
                     placement: Literal["placed", "unassigned"] | None = None, shift_id: int | None = None,
                     limit: int = 50, offset: int = 0,
                     actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    stmt = select(Technician)
    if q:
        stmt = stmt.where(or_(func.lower(Technician.full_name).like(like(q)), func.lower(Technician.home_city).like(like(q)),
                              func.lower(Technician.email).like(like(q))))
    if status:
        stmt = stmt.where(Technician.workforce_status == status)
    if state:
        stmt = stmt.where(Technician.home_state == state.upper())
    if shift_id:
        stmt = stmt.where(Technician.preferred_shift_id == shift_id)
    if placement:
        placed = select(Placement.technician_id).where(Placement.status.in_(ACTIVE_PLACEMENT_STATUSES))
        stmt = stmt.where(Technician.id.in_(placed) if placement == "placed" else Technician.id.not_in(placed))
    th = thresholds(db)
    return page(db, stmt.order_by(Technician.full_name), limit, offset, lambda t: technician_out(t, actor, th))


@router.post("/technicians", status_code=201, tags=["technicians"])
def create_technician(data: s.TechnicianCreate, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    t = ops.create_technician(db, actor, data)
    return technician_out(t, actor, thresholds(db), detail=True)


def _tech(db: Session, tid: int) -> Technician:
    t = db.get(Technician, tid)
    if t is None:
        raise NotFound("Technician", tid)
    return t


@router.get("/technicians/{tid}", tags=["technicians"])
def get_technician(tid: int, actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    t = _tech(db, tid)
    th = thresholds(db)
    out = technician_out(t, actor, th, detail=True)
    out["placements"] = [placement_out(p, actor, th) for p in sorted(t.placements, key=lambda p: p.start_date,
                                                                       reverse=True)]
    return out


@router.patch("/technicians/{tid}", tags=["technicians"])
def update_technician(tid: int, data: s.TechnicianUpdate, actor: Actor = Depends(WRITE),
                      db: Session = Depends(get_db)) -> dict:
    t = ops.update_technician(db, actor, tid, data)
    return technician_out(t, actor, thresholds(db), detail=True)


@router.put("/technicians/{tid}/credentials/{ctid}", tags=["technicians"])
def update_credential(tid: int, ctid: int, data: s.CredentialUpdate, actor: Actor = Depends(WRITE),
                      db: Session = Depends(get_db)) -> dict:
    return credential_out(ops.update_credential(db, actor, tid, ctid, data))


@router.get("/technicians/{tid}/activity", tags=["technicians"])
def technician_activity(tid: int, actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    _tech(db, tid)
    pids = select(Placement.id).where(Placement.technician_id == tid)
    logs = db.scalars(select(AuditLog).where(or_(
        (AuditLog.entity_type == "technician") & (AuditLog.entity_id == tid),
        (AuditLog.entity_type == "placement") & AuditLog.entity_id.in_(pids))).order_by(AuditLog.at.desc()).limit(100))
    notes = db.scalars(select(Note).where(Note.entity_type == "technician", Note.entity_id == tid)
                       .order_by(Note.created_at.desc()).limit(50))
    authors = {u.id: u.name for u in db.scalars(select(User))}
    return {"events": [{"at": a.at.isoformat(), "actor": a.actor, "channel": a.channel, "action": a.action,
                        "summary": a.summary} for a in logs],
            "notes": [{"id": n.id, "body": n.body, "author": authors.get(n.author_id, "—"),
                       "at": n.created_at.isoformat()} for n in notes]}


# ------------------------------------------------------------------ placements
@router.get("/placements", tags=["placements"])
def list_placements(status: str = "active", account_id: int | None = None, director_id: int | None = None,
                    technician_id: int | None = None, shift_id: int | None = None,
                    severity: Literal["critical", "urgent", "warning", "past_end"] | None = None,
                    renewal_stage: str | None = None, ends_within_days: int | None = Query(None, ge=0, le=730),
                    q: str | None = None, limit: int = 100, offset: int = 0,
                    actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    stmt = select(Placement).join(Technician)
    stmt = stmt.where(Placement.status.in_(ACTIVE_PLACEMENT_STATUSES) if status == "active"
                      else Placement.status == status) if status != "all" else stmt
    for col, val in ((Placement.account_id, account_id), (Placement.director_id, director_id),
                     (Placement.technician_id, technician_id), (Placement.shift_id, shift_id),
                     (Placement.renewal_stage, renewal_stage)):
        if val is not None:
            stmt = stmt.where(col == val)
    if q:
        stmt = stmt.where(func.lower(Technician.full_name).like(like(q)))
    th, t = thresholds(db), today()
    if ends_within_days is not None:
        stmt = stmt.where(Placement.end_date.is_not(None), Placement.end_date <= t + timedelta(days=ends_within_days))
    if severity == "past_end":
        stmt = stmt.where(Placement.needs_review.is_(True))
    elif severity:
        lo = {"critical": -1, "urgent": th["critical"], "warning": th["urgent"]}[severity]
        stmt = stmt.where(Placement.needs_review.is_(False), Placement.end_date.is_not(None),
                          Placement.end_date > t + timedelta(days=lo), Placement.end_date <= t + timedelta(days=th[severity]))
    stmt = stmt.order_by(Placement.end_date.is_(None), Placement.end_date, Technician.full_name)
    return page(db, stmt, limit, offset, lambda p: placement_out(p, actor, th))


@router.post("/placements", status_code=201, tags=["placements"])
def create_placement(data: s.PlacementCreate, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    return placement_out(ops.create_placement(db, actor, data), actor, thresholds(db))


def _placement(db: Session, pid: int) -> Placement:
    p = db.get(Placement, pid)
    if p is None:
        raise NotFound("Placement", pid)
    return p


@router.get("/placements/{pid}", tags=["placements"])
def get_placement(pid: int, actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    p = _placement(db, pid)
    out = placement_out(p, actor, thresholds(db))
    out["history"] = [{"at": h.at.isoformat(), "from_status": h.from_status, "to_status": h.to_status,
                       "from_stage": h.from_stage, "to_stage": h.to_stage, "actor": h.actor, "reason": h.reason}
                      for h in db.scalars(select(PlacementHistory).where(PlacementHistory.placement_id == pid)
                                          .order_by(PlacementHistory.at.desc()))]
    out["extensions"] = [{"old_end": e.old_end.isoformat() if e.old_end else None, "new_end": e.new_end.isoformat(),
                          "at": e.created_at.isoformat()}
                         for e in db.scalars(select(PlacementExtension).where(PlacementExtension.placement_id == pid))]
    return out


@router.patch("/placements/{pid}", tags=["placements"])
def update_placement(pid: int, data: s.PlacementUpdate, actor: Actor = Depends(WRITE),
                     db: Session = Depends(get_db)) -> dict:
    return placement_out(ops.update_placement(db, actor, pid, data), actor, thresholds(db))


@router.post("/placements/{pid}/status", tags=["placements"])
def change_status(pid: int, data: s.StatusChange, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    return placement_out(ops.change_status(db, actor, pid, data), actor, thresholds(db))


@router.post("/placements/{pid}/renewal", tags=["renewals"])
def set_renewal(pid: int, data: s.RenewalChange, actor: Actor = Depends(RENEW), db: Session = Depends(get_db)) -> dict:
    return placement_out(ops.set_renewal_stage(db, actor, pid, data), actor, thresholds(db))


@router.get("/placements/{pid}/renewal-request", tags=["renewals"])
def renewal_request_draft(pid: int, actor: Actor = Depends(NOTIFY), db: Session = Depends(get_db)) -> dict:
    p = _placement(db, pid)
    subject, body = messaging.default_renewal(p, actor.user.name)
    to = [c.email for c in p.account.contacts if c.receives_renewals and c.email]
    return {"subject": subject, "message": body, "to": to,
            "cc": [p.director.email] if p.director and p.director.email else []}


@router.post("/placements/{pid}/renewal-request", tags=["renewals"])
def send_renewal_request(pid: int, data: s.NudgeRequest, actor: Actor = Depends(NOTIFY),
                         db: Session = Depends(get_db)) -> dict:
    return messaging.send_renewal_request(db, actor, pid, data)


@router.post("/placements/{pid}/replacement", status_code=201, tags=["placements"])
def replacement(pid: int, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    r = ops.create_replacement_requisition(db, actor, pid)
    return {"requisition_id": r.id}


@router.get("/renewals", tags=["renewals"])
def renewals(actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    """Board: placements in the renewal window grouped by stage."""
    th = thresholds(db)
    stmt = select(Placement).where(Placement.status.in_(("On Site", "Outgoing")),
                                   or_(Placement.renewal_stage.is_not(None), Placement.needs_review.is_(True)))
    cols: dict[str, list] = {k: [] for k in ("Due", "Asked Customer", "Customer approved", "Tech signed",
                                             "Customer declined")}
    for p in db.scalars(stmt.order_by(Placement.end_date)):
        cols.setdefault(p.renewal_stage or "Due", []).append(placement_out(p, actor, th))
    return {"columns": [{"stage": k, "items": v} for k, v in cols.items()]}


# ------------------------------------------------------------------ days off
@router.get("/rdo", tags=["rdo"])
def list_rdo(start: date | None = None, end: date | None = None, technician_id: int | None = None,
             account_id: int | None = None, limit: int = 100, offset: int = 0,
             actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    stmt = select(RdoEntry)
    if start:
        stmt = stmt.where(RdoEntry.end_date >= start)
    if end:
        stmt = stmt.where(RdoEntry.start_date <= end)
    if technician_id:
        stmt = stmt.where(RdoEntry.technician_id == technician_id)
    if account_id:
        stmt = stmt.join(Placement, Placement.id == RdoEntry.placement_id).where(Placement.account_id == account_id)
    return page(db, stmt.order_by(RdoEntry.start_date.desc()), limit, offset, rdo_out)


@router.post("/rdo", status_code=201, tags=["rdo"])
def create_rdo(data: s.RdoCreate, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    return rdo_out(ops.log_days_off(db, actor, data))


@router.delete("/rdo/{rid}", status_code=204, tags=["rdo"])
def delete_rdo(rid: int, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> None:
    e = db.get(RdoEntry, rid)
    if e is None:
        raise NotFound("Days-off entry", rid)
    from app.services.audit import audit

    audit(db, actor, "technician", e.technician_id, "rdo_deleted", f"Removed days off {e.start_date}–{e.end_date}")
    db.delete(e)
    db.commit()


# ------------------------------------------------------------------ notes & alerts
@router.post("/notes", status_code=201, tags=["notes"])
def add_note(data: s.NoteCreate, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    n = ops.add_note(db, actor, data)
    return {"id": n.id, "body": n.body, "author": actor.user.name, "at": n.created_at.isoformat()}


@router.get("/alerts", tags=["alerts"])
def list_alerts(kind: str | None = None, severity: str | None = None, status: str = "open",
                actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    stmt = select(Alert).where(Alert.status == status)
    if kind:
        stmt = stmt.where(Alert.kind == kind)
    if severity:
        stmt = stmt.where(Alert.severity == severity)
    return page(db, stmt.order_by(Alert.due_on), 200, 0, lambda a: {
        "id": a.id, "kind": a.kind, "severity": a.severity, "title": a.title, "entity_type": a.entity_type,
        "entity_id": a.entity_id, "due_on": a.due_on.isoformat() if a.due_on else None})
