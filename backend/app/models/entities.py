"""SQLAlchemy models. Portable across SQLite and Azure SQL:
no arrays (days are a 7-bit mask), no native enums (String + CHECK), JSON stored as text/NVARCHAR(MAX)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.core.timeutil import now_utc


class Base(DeclarativeBase):
    pass


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN (" + ",".join(f"'{v}'" for v in values) + ")"


# ---- enumerations (string values stored in the DB) -------------------------------------------
ROLES = ("admin", "recruiter", "director", "viewer", "finance")
TECH_STATUSES = ("Active", "Prospect", "Terminated")
PLACEMENT_STATUSES = ("Inbound", "On Site", "Outgoing", "Completed", "Terminated")
ACTIVE_PLACEMENT_STATUSES = ("Inbound", "On Site", "Outgoing")
RENEWAL_STAGES = ("Due", "Asked Customer", "Customer approved", "Tech signed", "Customer declined")
EMPLOYMENT_TYPES = ("Travel", "Local")
REQ_TYPES = ("New", "Replacement")
REQ_STATUSES = ("Open", "Filled", "Cancelled")
LEAD_STAGES = ("Contacted", "Interested", "Screened", "Offer sent", "Offer accepted", "Closed")
CHECK_STATUSES = ("Pending", "Scheduled", "Clear", "Failed")
ONBOARDING_STATUSES = ("Pending", "Clear", "Offer withdrew", "Ghosted", "Facility changed")
CRED_STATUSES = ("Pending", "Complete", "Expired", "Waived")


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class User(Base, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(_in("role", ROLES), name="ck_users_role"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)  # always stored lower-case
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20), default="recruiter")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    entra_oid: Mapped[str | None] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))  # local auth only
    preferences: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # assistant tone etc.
    director_id: Mapped[int | None] = mapped_column(ForeignKey("directors.id"))
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)  # local sign-in lockout
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    """A signed-in browser. The browser holds only an HttpOnly cookie (a signed JWT carrying a random session id);
    the hash of that id is stored here so sessions can be revoked (sign out, user deactivated, role changed)."""
    __tablename__ = "user_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    sid_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    method: Mapped[str] = mapped_column(String(10))  # entra | local
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(255))


class Director(Base, TimestampMixin):
    __tablename__ = "directors"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(30))
    region: Mapped[str | None] = mapped_column(String(80))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Account(Base, TimestampMixin):
    __tablename__ = "accounts"
    __table_args__ = (CheckConstraint("open_slots >= 0", name="ck_accounts_slots"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    address: Mapped[str | None] = mapped_column(String(255))
    city: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(2))
    zip: Mapped[str | None] = mapped_column(String(10))
    phone: Mapped[str | None] = mapped_column(String(30))
    target_headcount: Mapped[int] = mapped_column(Integer, default=0)
    open_slots: Mapped[int] = mapped_column(Integer, default=0)
    facility_deadline: Mapped[date | None] = mapped_column(Date)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(Text)
    contacts: Mapped[list[AccountContact]] = relationship(back_populates="account", cascade="all, delete-orphan")
    requirements: Mapped[list[AccountRequirement]] = relationship(cascade="all, delete-orphan")


class AccountContact(Base):
    __tablename__ = "account_contacts"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    title: Mapped[str | None] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(30))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    receives_renewals: Mapped[bool] = mapped_column(Boolean, default=True)
    account: Mapped[Account] = relationship(back_populates="contacts")


class Shift(Base):
    __tablename__ = "shifts"
    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(60), unique=True)  # e.g. "7:00a–3:30p"
    start_time: Mapped[str] = mapped_column(String(5))  # "07:00"
    end_time: Mapped[str] = mapped_column(String(5))  # "15:30"
    notes: Mapped[str | None] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class CredentialType(Base):
    __tablename__ = "credential_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    expires: Mapped[bool] = mapped_column(Boolean, default=False)
    validity_months: Mapped[int | None] = mapped_column(Integer)
    required_by_default: Mapped[bool] = mapped_column(Boolean, default=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class AccountRequirement(Base):
    __tablename__ = "account_requirements"
    __table_args__ = (UniqueConstraint("account_id", "credential_type_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    credential_type_id: Mapped[int] = mapped_column(ForeignKey("credential_types.id"))
    credential_type: Mapped[CredentialType] = relationship()


class Tag(Base):
    __tablename__ = "tags"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    color: Mapped[str] = mapped_column(String(20), default="info")


class EntityTag(Base):
    __tablename__ = "entity_tags"
    __table_args__ = (UniqueConstraint("entity_type", "entity_id", "tag_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[int] = mapped_column(Integer)
    tag_id: Mapped[int] = mapped_column(ForeignKey("tags.id", ondelete="CASCADE"))
    tag: Mapped[Tag] = relationship()


class Note(Base, TimestampMixin):
    __tablename__ = "notes"
    __table_args__ = (Index("ix_notes_entity", "entity_type", "entity_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[int] = mapped_column(Integer)
    body: Mapped[str] = mapped_column(Text)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    author: Mapped[User | None] = relationship()


class Technician(Base, TimestampMixin):
    __tablename__ = "technicians"
    __table_args__ = (
        CheckConstraint(_in("workforce_status", TECH_STATUSES), name="ck_tech_status"),
        Index("ix_tech_name", "full_name"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(150))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(30))
    home_city: Mapped[str | None] = mapped_column(String(100))
    home_state: Mapped[str | None] = mapped_column(String(2))
    workforce_status: Mapped[str] = mapped_column(String(20), default="Active")
    preferred_shift_id: Mapped[int | None] = mapped_column(ForeignKey("shifts.id"))
    travel_radius_miles: Mapped[int | None] = mapped_column(Integer)
    pay_rate: Mapped[float | None] = mapped_column(Numeric(10, 2))  # masked by role
    bill_rate: Mapped[float | None] = mapped_column(Numeric(10, 2))  # masked by role
    termination_reason: Mapped[str | None] = mapped_column(String(255))  # masked by role
    notes: Mapped[str | None] = mapped_column(Text)
    new_hire_competency_on: Mapped[date | None] = mapped_column(Date)
    annual_competency_due: Mapped[date | None] = mapped_column(Date)
    preferred_shift: Mapped[Shift | None] = relationship()
    credentials: Mapped[list[TechnicianCredential]] = relationship(back_populates="technician",
                                                                   cascade="all, delete-orphan")
    placements: Mapped[list[Placement]] = relationship(back_populates="technician",
                                                       order_by="desc(Placement.start_date)")


class Document(Base, TimestampMixin):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_type: Mapped[str] = mapped_column(String(30))  # "technician"
    owner_id: Mapped[int] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    storage_key: Mapped[str] = mapped_column(String(500), unique=True)
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    credential_type_id: Mapped[int | None] = mapped_column(ForeignKey("credential_types.id"))
    extraction_status: Mapped[str] = mapped_column(String(20), default="none")  # none|queued|done|failed|blocked
    extraction: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class TechnicianCredential(Base, TimestampMixin):
    __tablename__ = "technician_credentials"
    __table_args__ = (UniqueConstraint("technician_id", "credential_type_id"),
                      CheckConstraint(_in("status", CRED_STATUSES), name="ck_cred_status"))
    id: Mapped[int] = mapped_column(primary_key=True)
    technician_id: Mapped[int] = mapped_column(ForeignKey("technicians.id", ondelete="CASCADE"))
    credential_type_id: Mapped[int] = mapped_column(ForeignKey("credential_types.id"))
    status: Mapped[str] = mapped_column(String(20), default="Pending")
    completed_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    number: Mapped[str | None] = mapped_column(String(80))
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    verified_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    technician: Mapped[Technician] = relationship(back_populates="credentials")
    credential_type: Mapped[CredentialType] = relationship()


class Requisition(Base, TimestampMixin):
    __tablename__ = "requisitions"
    __table_args__ = (CheckConstraint(_in("status", REQ_STATUSES), name="ck_req_status"),
                      CheckConstraint(_in("req_type", REQ_TYPES), name="ck_req_type"))
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    req_type: Mapped[str] = mapped_column(String(20), default="New")
    replaces_technician_id: Mapped[int | None] = mapped_column(ForeignKey("technicians.id"))
    shift_id: Mapped[int | None] = mapped_column(ForeignKey("shifts.id"))
    days_mask: Mapped[int] = mapped_column(Integer, default=0b0011111)  # bit0=Mon … bit6=Sun
    weekend: Mapped[bool] = mapped_column(Boolean, default=False)
    on_call: Mapped[bool] = mapped_column(Boolean, default=False)
    scheduling_notes: Mapped[str | None] = mapped_column(Text)
    employment_type: Mapped[str | None] = mapped_column(String(10))
    stipend_mi: Mapped[float | None] = mapped_column(Numeric(10, 2))
    stipend_housing: Mapped[float | None] = mapped_column(Numeric(10, 2))
    hourly_rate: Mapped[float | None] = mapped_column(Numeric(10, 2))
    requested_start: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="Open")
    filled_by_technician_id: Mapped[int | None] = mapped_column(ForeignKey("technicians.id"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    account: Mapped[Account] = relationship()
    shift: Mapped[Shift | None] = relationship()
    replaces: Mapped[Technician | None] = relationship(foreign_keys=[replaces_technician_id])
    filled_by: Mapped[Technician | None] = relationship(foreign_keys=[filled_by_technician_id])


class Lead(Base, TimestampMixin):
    __tablename__ = "leads"
    __table_args__ = (CheckConstraint(_in("stage", LEAD_STAGES), name="ck_lead_stage"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(255))
    home_city: Mapped[str | None] = mapped_column(String(100))
    home_state: Mapped[str | None] = mapped_column(String(2))
    stage: Mapped[str] = mapped_column(String(20), default="Contacted")
    stage_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    hire_type: Mapped[str | None] = mapped_column(String(10))
    available_from: Mapped[date | None] = mapped_column(Date)
    available_until: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str | None] = mapped_column(String(40))
    recruiter_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    requisition_id: Mapped[int | None] = mapped_column(ForeignKey("requisitions.id"))
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("technicians.id"))
    note: Mapped[str | None] = mapped_column(Text)
    recruiter: Mapped[User | None] = relationship()
    requisition: Mapped[Requisition | None] = relationship()


class Onboarding(Base, TimestampMixin):
    __tablename__ = "onboarding"
    __table_args__ = (CheckConstraint(_in("status", ONBOARDING_STATUSES), name="ck_onb_status"),
                      CheckConstraint(_in("background", CHECK_STATUSES), name="ck_onb_bg"),
                      CheckConstraint(_in("medical", CHECK_STATUSES), name="ck_onb_med"),
                      CheckConstraint(_in("competency", CHECK_STATUSES), name="ck_onb_comp"))
    id: Mapped[int] = mapped_column(primary_key=True)
    technician_id: Mapped[int] = mapped_column(ForeignKey("technicians.id"))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    requisition_id: Mapped[int | None] = mapped_column(ForeignKey("requisitions.id"))
    recruiter_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    start_date: Mapped[date | None] = mapped_column(Date)
    employment_type: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="Pending")
    background: Mapped[str] = mapped_column(String(20), default="Pending")
    medical: Mapped[str] = mapped_column(String(20), default="Pending")
    competency: Mapped[str] = mapped_column(String(20), default="Pending")
    scheduled_on: Mapped[date | None] = mapped_column(Date)
    last_nudged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    technician: Mapped[Technician] = relationship()
    account: Mapped[Account | None] = relationship()
    recruiter: Mapped[User | None] = relationship()


class Placement(Base, TimestampMixin):
    __tablename__ = "placements"
    __table_args__ = (
        CheckConstraint(_in("status", PLACEMENT_STATUSES), name="ck_placement_status"),
        CheckConstraint("renewal_stage IS NULL OR " + _in("renewal_stage", RENEWAL_STAGES), name="ck_renewal_stage"),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="ck_placement_dates"),
        # Business rule: a technician can be placed at only ONE account at a time.
        # Filtered unique index works on both SQLite (partial index) and SQL Server (filtered index).
        Index("uq_one_active_placement_per_tech", "technician_id", unique=True,
              sqlite_where=text(_in("status", ACTIVE_PLACEMENT_STATUSES)),
              mssql_where=text(_in("status", ACTIVE_PLACEMENT_STATUSES))),
        Index("ix_placements_end", "end_date"),
        Index("ix_placements_account", "account_id", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    technician_id: Mapped[int] = mapped_column(ForeignKey("technicians.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    director_id: Mapped[int | None] = mapped_column(ForeignKey("directors.id"))
    shift_id: Mapped[int | None] = mapped_column(ForeignKey("shifts.id"))
    requisition_id: Mapped[int | None] = mapped_column(ForeignKey("requisitions.id"))
    days_mask: Mapped[int] = mapped_column(Integer, default=0b0011111)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    employment_type: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="Inbound")
    renewal_stage: Mapped[str | None] = mapped_column(String(30))
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)  # end passed, no decision
    pay_rate: Mapped[float | None] = mapped_column(Numeric(10, 2))
    bill_rate: Mapped[float | None] = mapped_column(Numeric(10, 2))
    comment: Mapped[str | None] = mapped_column(String(500))
    end_reason: Mapped[str | None] = mapped_column(String(255))
    technician: Mapped[Technician] = relationship(back_populates="placements")
    account: Mapped[Account] = relationship()
    director: Mapped[Director | None] = relationship()
    shift: Mapped[Shift | None] = relationship()


class PlacementExtension(Base):
    __tablename__ = "placement_extensions"
    id: Mapped[int] = mapped_column(primary_key=True)
    placement_id: Mapped[int] = mapped_column(ForeignKey("placements.id", ondelete="CASCADE"))
    old_end: Mapped[date | None] = mapped_column(Date)
    new_end: Mapped[date] = mapped_column(Date)
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class PlacementHistory(Base):
    __tablename__ = "placement_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    placement_id: Mapped[int] = mapped_column(ForeignKey("placements.id", ondelete="CASCADE"), index=True)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    from_stage: Mapped[str | None] = mapped_column(String(30))
    to_stage: Mapped[str | None] = mapped_column(String(30))
    actor: Mapped[str] = mapped_column(String(120))  # user email or "system"
    reason: Mapped[str | None] = mapped_column(String(255))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class RdoEntry(Base, TimestampMixin):
    __tablename__ = "rdo_entries"
    __table_args__ = (CheckConstraint("end_date >= start_date", name="ck_rdo_dates"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    technician_id: Mapped[int] = mapped_column(ForeignKey("technicians.id"))
    placement_id: Mapped[int | None] = mapped_column(ForeignKey("placements.id"))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    reason: Mapped[str | None] = mapped_column(String(200))
    logged_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    technician: Mapped[Technician] = relationship()
    placement: Mapped[Placement | None] = relationship()

    @property
    def days(self) -> int:
        return (self.end_date - self.start_date).days + 1


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (UniqueConstraint("kind", "entity_type", "entity_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))  # contract_expiry | credential_expiry | past_end | competency_due
    severity: Mapped[str] = mapped_column(String(20))  # critical | urgent | warning
    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(255))
    due_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | resolved
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(10), default="email")
    to: Mapped[str] = mapped_column(Text)  # comma separated
    subject: Mapped[str] = mapped_column(String(255))
    body_html: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(40))  # nudge | renewal | report
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | sent | failed | suppressed
    error: Mapped[str | None] = mapped_column(Text)
    related_type: Mapped[str | None] = mapped_column(String(30))
    related_id: Mapped[int | None] = mapped_column(Integer)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_entity", "entity_type", "entity_id"), Index("ix_audit_at", "at"))
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    actor: Mapped[str] = mapped_column(String(255))
    channel: Mapped[str] = mapped_column(String(20), default="web")  # web | assistant | mcp | system
    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(60))
    summary: Mapped[str] = mapped_column(String(500))
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class JobRun(Base):
    __tablename__ = "job_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    job: Mapped[str] = mapped_column(String(60), index=True)
    trigger: Mapped[str] = mapped_column(String(20), default="schedule")  # schedule | manual
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | ok | failed | skipped
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class ChatSession(Base, TimestampMixin):
    __tablename__ = "chat_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="New conversation")
    messages: Mapped[list[ChatMessage]] = relationship(back_populates="session", order_by="ChatMessage.id",
                                                       cascade="all, delete-orphan")


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # user | assistant | system_notice
    content: Mapped[str] = mapped_column(Text)  # user text, or sanitized HTML for assistant
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # tools used, pending action ids, flags
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    session: Mapped[ChatSession] = relationship(back_populates="messages")


class PendingAction(Base):
    """A write requested through the assistant or MCP. Nothing changes until a human confirms it."""
    __tablename__ = "pending_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    session_id: Mapped[int | None] = mapped_column(ForeignKey("chat_sessions.id", ondelete="SET NULL"))
    channel: Mapped[str] = mapped_column(String(20), default="assistant")
    tool: Mapped[str] = mapped_column(String(60))
    args: Mapped[dict[str, Any]] = mapped_column(JSON)
    summary: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|done|cancelled|expired|failed
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AiRun(Base):
    __tablename__ = "ai_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    feature: Mapped[str] = mapped_column(String(40))  # chat | extraction | draft
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    model: Mapped[str] = mapped_column(String(60))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    tools_used: Mapped[list[str] | None] = mapped_column(JSON)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    block_reason: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
