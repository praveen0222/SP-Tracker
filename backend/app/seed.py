"""Creates reference data, an admin user and (optionally) fictional sample data.

  python -m app.seed               # reference lists + admin user (safe to re-run)
  python -m app.seed --sample      # plus fictional demo records (local/dev only)

All sample names, hospitals and contacts are invented."""
from __future__ import annotations

import random
import sys
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rbac import SYSTEM
from app.core.security import hash_password
from app.core.timeutil import today
from app.db.session import SessionLocal
from app.domain import ops
from app.domain.alerts import refresh_alerts
from app.models import Account, CredentialType, Director, Placement, Shift, User
from app.schemas import ops as s

SHIFTS = [("1st shift", "07:00", "15:30"), ("2nd shift", "15:00", "23:30"), ("3rd shift", "23:00", "07:30"),
          ("Day 12s", "07:00", "19:30"), ("Night 12s", "19:00", "07:30")]
CRED_TYPES = [("CRCST certification", True, 12), ("Background check", False, None), ("Drug screen", False, None),
              ("TB test", True, 12), ("Hepatitis B vaccination", False, None), ("Flu vaccination", True, 12),
              ("BLS / CPR", True, 24), ("New-hire competency", False, None)]
DIRECTORS = [("Morgan Hale", "Southeast"), ("Priya Natarajan", "Midwest"), ("Diego Alvarez", "Southwest"),
             ("Renee Whitaker", "Northeast")]
ACCOUNTS = [("Riverside Regional Medical Center", "Atlanta", "GA", 6), ("Lakeshore General Hospital", "Chicago", "IL", 5),
            ("Desert Valley Health", "Phoenix", "AZ", 4), ("Harborview Community Hospital", "Tampa", "FL", 4),
            ("Pinecrest University Hospital", "Raleigh", "NC", 5), ("Summit Ridge Medical", "Denver", "CO", 3),
            ("Bayside Surgical Center", "Houston", "TX", 4), ("Maple Grove Hospital", "Columbus", "OH", 3)]
FIRST = ["Avery", "Jordan", "Taylor", "Casey", "Riley", "Morgan", "Jamie", "Quinn", "Reese", "Skyler", "Dakota",
         "Emerson", "Hayden", "Rowan", "Parker", "Logan", "Cameron", "Sawyer", "Kendall", "Blake", "Elliot", "Harper"]
LAST = ["Brooks", "Carter", "Diaz", "Ellis", "Foster", "Griffin", "Hayes", "Irving", "Jensen", "Keller", "Lopez",
        "Mitchell", "Nguyen", "Owens", "Patel", "Reyes", "Sullivan", "Turner", "Vaughn", "Walsh", "Young", "Zimmerman"]
CITIES = [("Atlanta", "GA"), ("Macon", "GA"), ("Chicago", "IL"), ("Naperville", "IL"), ("Phoenix", "AZ"),
          ("Tucson", "AZ"), ("Tampa", "FL"), ("Orlando", "FL"), ("Raleigh", "NC"), ("Durham", "NC"),
          ("Denver", "CO"), ("Houston", "TX"), ("Austin", "TX"), ("Columbus", "OH"), ("Dayton", "OH")]


def seed_reference(db: Session) -> None:
    st = get_settings()
    if not db.scalar(select(func.count()).select_from(Shift)):
        db.add_all(Shift(label=a, start_time=b, end_time=c) for a, b, c in SHIFTS)
    if not db.scalar(select(func.count()).select_from(CredentialType)):
        db.add_all(CredentialType(name=n, expires=e, validity_months=m, required_by_default=n != "New-hire competency")
                   for n, e, m in CRED_TYPES)
    if not db.scalar(select(func.count()).select_from(Director)):
        db.add_all(Director(name=n, region=r, email=f"{n.split()[0].lower()}.{n.split()[1].lower()}@example.com")
                   for n, r in DIRECTORS)
    email = st.seed_admin_email.lower()
    if not db.scalar(select(User).where(func.lower(User.email) == email)):
        db.add(User(email=email, name="Tracker Admin", role="admin", is_active=True, preferences={},
                    password_hash=hash_password(st.seed_admin_password) if st.auth_mode == "local" else None))
    db.commit()


def seed_sample(db: Session) -> None:
    if db.scalar(select(func.count()).select_from(Account)):
        print("Sample data already present; skipping.")
        return
    rnd = random.Random(42)
    t = today()
    pw = hash_password(get_settings().seed_admin_password)
    for name, role in (("Rita Recruiter", "recruiter"), ("Dana Director", "director"), ("Vic Viewer", "viewer"),
                       ("Fran Finance", "finance")):
        db.add(User(email=f"{role}@example.com", name=name, role=role, is_active=True, preferences={}, password_hash=pw))
    db.commit()
    recruiter = db.scalar(select(User).where(User.role == "recruiter"))
    directors = list(db.scalars(select(Director)))
    shifts = list(db.scalars(select(Shift)))
    creds = list(db.scalars(select(CredentialType)))

    accounts = []
    for i, (name, city, state, target) in enumerate(ACCOUNTS):
        acc = ops.save_account(db, SYSTEM, s.AccountIn(name=name, city=city, state=state, target_headcount=target,
                                                       open_slots=0, phone=f"(555) 01{i}-20{i}0",
                                                       address=f"{100 + i * 25} Health Pkwy", zip=f"{30300 + i * 7}"))
        ops.save_contact(db, SYSTEM, acc.id, s.ContactIn(name=f"{FIRST[i]} {LAST[-i - 1]}", title="SPD Manager",
                                                         email=f"spd.manager{i}@example.org", is_primary=True))
        accounts.append(acc)

    techs = []
    for i in range(34):
        city, state = CITIES[i % len(CITIES)]
        name = f"{FIRST[i % len(FIRST)]} {LAST[(i * 7 + i // len(FIRST)) % len(LAST)]}"  # unique pairs
        status = "Prospect" if i >= 30 else "Active"
        techs.append(ops.create_technician(db, SYSTEM, s.TechnicianCreate(
            full_name=name, email=f"tech{i:02d}@example.com", phone=f"555-{200 + i}-{1000 + i}",
            home_city=city, home_state=state, workforce_status=status, preferred_shift_id=shifts[i % 5].id,
            travel_radius_miles=rnd.choice([50, 150, 500, 2000]), pay_rate=28 + i % 9, bill_rate=52 + i % 13)))

    # Credentials: most complete, a few expiring soon or missing
    for i, tech in enumerate(techs):
        for c in tech.credentials:
            if (i + c.credential_type_id) % 7 == 0:
                continue  # leave pending
            ct = next(x for x in creds if x.id == c.credential_type_id)
            done = t - timedelta(days=rnd.randint(30, 330))
            exp = (t + timedelta(days=rnd.choice([9, 25, 45, 120, 200]))) if ct.expires else None
            ops.update_credential(db, SYSTEM, tech.id, ct.id, s.CredentialUpdate(status="Complete", completed_on=done,
                                                                                 expires_on=exp))

    # Placements with a spread of end dates (critical / urgent / warning / healthy / past end / inbound)
    offsets = [5, 12, 18, 26, 33, 38, 44, 49, 60, 75, 90, 110, 130, 150, 170, 190, -3, -9, 200, 240, 260, 300]
    for i, days_to_end in enumerate(offsets):
        acc = accounts[i % len(accounts)]
        start = t + timedelta(days=days_to_end - 91) if days_to_end > 0 else t - timedelta(days=95)
        end = t + timedelta(days=days_to_end)
        if i >= 20:  # inbound: starts in the future
            start, end = t + timedelta(days=7 + i), t + timedelta(days=7 + i + 91)
        ops.create_placement(db, SYSTEM, s.PlacementCreate(
            technician_id=techs[i].id, account_id=acc.id, director_id=directors[i % len(directors)].id,
            shift_id=shifts[i % 5].id, days=["Mon", "Tue", "Wed", "Thu", "Fri"], start_date=start, end_date=end,
            employment_type="Travel" if i % 3 else "Local", pay_rate=30 + i % 6, bill_rate=58 + i % 8))
    ops.roll_statuses(db, SYSTEM)  # flags the past-end ones and opens renewal windows

    # Move a few renewals along the board
    for p, stage in zip(db.scalars(select(Placement).where(Placement.renewal_stage == "Due").order_by(Placement.end_date)),
                        ["Asked Customer", "Customer approved", "Asked Customer"], strict=False):
        ops.set_renewal_stage(db, SYSTEM, p.id, s.RenewalChange(stage=stage))

    # Open requisitions, leads and onboarding
    reqs = []
    for i, acc in enumerate(accounts[:5]):
        reqs.append(ops.create_requisition(db, SYSTEM, s.RequisitionCreate(
            account_id=acc.id, shift_id=shifts[i % 3].id, days=["Mon", "Tue", "Wed", "Thu", "Fri"],
            employment_type="Travel", requested_start=t + timedelta(days=14 + i * 5), hourly_rate=31 + i,
            stipend_housing=1200, stipend_mi=350, scheduling_notes="Weekend rotation every 4th week")))
    stages = ["Contacted", "Interested", "Screened", "Offer sent", "Contacted", "Interested"]
    for i, stage in enumerate(stages):
        city, state = CITIES[(i * 3) % len(CITIES)]
        ops.create_lead(db, SYSTEM, s.LeadCreate(full_name=f"{FIRST[-i - 1]} {LAST[i * 3 % len(LAST)]}",
                                                 home_city=city, home_state=state, stage=stage, hire_type="Travel",
                                                 source=rnd.choice(["Indeed", "Referral", "LinkedIn"]),
                                                 recruiter_id=recruiter.id, requisition_id=reqs[i % len(reqs)].id))
    for i, tech in enumerate(techs[30:33]):
        o = ops.create_onboarding(db, SYSTEM, s.OnboardingCreate(technician_id=tech.id, account_id=accounts[i].id,
                                                                 recruiter_id=recruiter.id, employment_type="Travel",
                                                                 start_date=t + timedelta(days=21 + i * 7)))
        ops.update_onboarding(db, SYSTEM, o.id, s.OnboardingUpdate(background="Clear" if i else "Scheduled",
                                                                   medical="Clear" if i == 2 else "Pending"))

    # Days off
    placed = list(db.scalars(select(Placement).where(Placement.status == "On Site").limit(6)))
    for i, p in enumerate(placed):
        d0 = t + timedelta(days=3 + i * 4)
        ops.log_days_off(db, SYSTEM, s.RdoCreate(technician_id=p.technician_id, start_date=d0,
                                                 end_date=d0 + timedelta(days=i % 3), reason="Personal"))
    for acc in accounts:
        acc.open_slots = max(acc.target_headcount - db.scalar(select(func.count()).select_from(Placement).where(
            Placement.account_id == acc.id, Placement.status.in_(("On Site", "Inbound")))), 0)
    db.commit()
    refresh_alerts(db)
    print(f"Sample data: {len(accounts)} accounts, {len(techs)} technicians, {len(offsets)} placements.")


def migrate() -> None:
    """alembic upgrade head (same for SQLite and Azure SQL)."""
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    command.upgrade(cfg, "head")


def main() -> None:
    if "--no-migrate" not in sys.argv:
        migrate()
    db = SessionLocal()
    try:
        seed_reference(db)
        if "--sample" in sys.argv:
            if get_settings().environment == "prod":
                raise SystemExit("Refusing to load sample data in production.")
            seed_sample(db)
        print("Seed complete.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
