"""Business rules in the domain layer (shared by web, assistant and MCP)."""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.rbac import SYSTEM
from app.core.timeutil import today
from app.domain import ops
from app.domain.errors import DomainError
from app.models import Account, Onboarding, Placement, Requisition, Technician
from app.schemas import ops as s


def _placed(db) -> Placement:
    return db.scalar(select(Placement).where(Placement.status == "On Site").limit(1))


def test_same_technician_cannot_be_at_two_accounts(db):
    p = _placed(db)
    other = db.scalar(select(Account).where(Account.id != p.account_id).limit(1))
    with pytest.raises(DomainError) as e:
        ops.create_placement(db, SYSTEM, s.PlacementCreate(technician_id=p.technician_id, account_id=other.id,
                                                           start_date=today()))
    assert e.value.code == "technician_already_placed"


def test_database_index_also_blocks_double_placement(db):
    """Even if the service check were bypassed, the filtered unique index rejects it."""
    p = _placed(db)
    other = db.scalar(select(Account).where(Account.id != p.account_id).limit(1))
    db.add(Placement(technician_id=p.technician_id, account_id=other.id, start_date=today(), status="Inbound",
                     days_mask=31))
    with pytest.raises(DomainError) as e:
        ops._commit(db)
    assert e.value.code == "technician_already_placed"


def test_add_technician_linked_to_requisition_places_and_fills(db):
    req = db.scalar(select(Requisition).where(Requisition.status == "Open").limit(1))
    t = ops.create_technician(db, SYSTEM, s.TechnicianCreate(
        full_name="Test Linked", home_state="GA",
        assignment=s.Assignment(mode="place", requisition_id=req.id, start_date=today() + timedelta(days=10),
                                end_date=today() + timedelta(days=100))))
    p = ops.active_placement(db, t.id)
    assert p is not None and p.account_id == req.account_id and p.status == "Inbound"
    db.refresh(req)
    assert req.status == "Filled" and req.filled_by_technician_id == t.id


def test_add_technician_onboarding_mode(db):
    acc = db.scalar(select(Account).limit(1))
    t = ops.create_technician(db, SYSTEM, s.TechnicianCreate(
        full_name="Test Onboard", workforce_status="Prospect",
        assignment=s.Assignment(mode="onboard", account_id=acc.id)))
    assert ops.active_placement(db, t.id) is None
    onb = db.scalars(select(Onboarding).where(Onboarding.technician_id == t.id)).all()
    assert [o.account_id for o in onb] == [acc.id]


def test_assignment_requires_account_or_requisition():
    with pytest.raises(ValueError):
        s.Assignment(mode="place", start_date=today())


def test_status_machine_rejects_invalid_transition(db):
    p = db.scalar(select(Placement).where(Placement.status == "Inbound").limit(1))
    with pytest.raises(DomainError):
        ops.change_status(db, SYSTEM, p.id, s.StatusChange(to_status="Outgoing"))


def test_terminate_needs_reason(db):
    p = _placed(db)
    with pytest.raises(DomainError):
        ops.change_status(db, SYSTEM, p.id, s.StatusChange(to_status="Terminated"))


def test_tech_signed_extends_contract(db):
    p = db.scalar(select(Placement).where(Placement.status == "On Site", Placement.end_date.is_not(None))
                  .order_by(Placement.end_date.desc()).limit(1))
    new_end = p.end_date + timedelta(days=91)
    ops.set_renewal_stage(db, SYSTEM, p.id, s.RenewalChange(stage="Tech signed", new_end_date=new_end))
    db.refresh(p)
    assert p.end_date == new_end


def test_cannot_terminate_technician_while_placed(db):
    p = _placed(db)
    with pytest.raises(DomainError):
        ops.update_technician(db, SYSTEM, p.technician_id, s.TechnicianUpdate(workforce_status="Terminated"))


def test_us_validation():
    with pytest.raises(ValueError):
        s.TechnicianCreate(full_name="Bad State", home_state="XX")
    assert s.TechnicianCreate(full_name="Ok", phone="+1 404 555 0100").phone == "(404) 555-0100"


def test_roll_statuses_is_idempotent(db):
    ops.roll_statuses(db, SYSTEM)
    again = ops.roll_statuses(db, SYSTEM)
    assert again["started"] == 0 and again["auto_completed"] == 0 and again["flagged_past_end"] == 0


def test_seed_has_past_end_flagged(db):
    assert db.scalar(select(Placement).where(Placement.needs_review.is_(True)).limit(1)) is not None
    assert db.scalar(select(Technician).limit(1)) is not None
