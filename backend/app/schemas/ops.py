"""Input models shared by the REST API, the assistant tools and the MCP server.
Because all three channels validate with the same models, a rule enforced here holds everywhere."""
from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY",
    "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH",
    "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "PR",
}
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

TechStatus = Literal["Active", "Prospect", "Terminated"]
PlacementStatus = Literal["Inbound", "On Site", "Outgoing", "Completed", "Terminated"]
RenewalStage = Literal["Due", "Asked customer", "Customer approved", "Tech signed", "Customer declined"]
Employment = Literal["Travel", "Local"]
LeadStage = Literal["Contacted", "Interested", "Screened", "Offer sent", "Offer accepted", "Closed"]
CheckStatus = Literal["Pending", "Scheduled", "Clear", "Failed"]
OnbStatus = Literal["Pending", "Clear", "Offer withdrew", "Ghosted", "Facility changed"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _state(v: str | None) -> str | None:
    if v is None or v == "":
        return None
    v = v.upper()
    if v not in US_STATES:
        raise ValueError("Use a 2-letter US state code, e.g. GA")
    return v


def _phone(v: str | None) -> str | None:
    if not v:
        return None
    digits = re.sub(r"\D", "", v)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        raise ValueError("Use a 10-digit US phone number")
    return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"


def days_to_mask(days: list[str] | None) -> int:
    if not days:
        return 0b0011111
    return sum(1 << DAY_NAMES.index(d) for d in days)


def mask_to_days(mask: int) -> list[str]:
    return [d for i, d in enumerate(DAY_NAMES) if mask & (1 << i)]


Day = Literal["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


class Assignment(Strict):
    """Optional link made while adding a technician: place them at an account (optionally filling a
    requisition), or start onboarding for that account/requisition."""
    mode: Literal["place", "onboard"] = Field(description="place = create a placement now; onboard = start "
                                              "onboarding checks for this account first")
    account_id: int | None = Field(None, description="Account (hospital). Optional when requisition_id is given")
    requisition_id: int | None = Field(None, description="Requisition being filled")
    start_date: date | None = None
    end_date: date | None = None
    director_id: int | None = None
    shift_id: int | None = None
    days: list[Day] | None = None
    employment_type: Employment | None = None

    @model_validator(mode="after")
    def check(self) -> Assignment:
        if not self.account_id and not self.requisition_id:
            raise ValueError("Choose an account or a requisition")
        if self.mode == "place" and not self.start_date:
            raise ValueError("A start date is needed to place the technician")
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("End date must be on or after the start date")
        return self


class TechnicianCreate(Strict):
    full_name: str = Field(min_length=2, max_length=150)
    email: EmailStr | None = None
    phone: str | None = None
    home_city: str | None = Field(None, max_length=100)
    home_state: str | None = None
    workforce_status: TechStatus = "Active"
    preferred_shift_id: int | None = None
    travel_radius_miles: int | None = Field(None, ge=0, le=5000)
    pay_rate: float | None = Field(None, ge=0)
    bill_rate: float | None = Field(None, ge=0)
    notes: str | None = Field(None, max_length=4000)
    assignment: Assignment | None = None

    _s = field_validator("home_state")(classmethod(lambda cls, v: _state(v)))
    _p = field_validator("phone")(classmethod(lambda cls, v: _phone(v)))


class TechnicianUpdate(Strict):
    full_name: str | None = Field(None, min_length=2, max_length=150)
    email: EmailStr | None = None
    phone: str | None = None
    home_city: str | None = None
    home_state: str | None = None
    workforce_status: TechStatus | None = None
    preferred_shift_id: int | None = None
    travel_radius_miles: int | None = Field(None, ge=0, le=5000)
    pay_rate: float | None = Field(None, ge=0)
    bill_rate: float | None = Field(None, ge=0)
    termination_reason: str | None = None
    notes: str | None = None
    annual_competency_due: date | None = None
    new_hire_competency_on: date | None = None

    _s = field_validator("home_state")(classmethod(lambda cls, v: _state(v)))
    _p = field_validator("phone")(classmethod(lambda cls, v: _phone(v)))


class PlacementCreate(Strict):
    technician_id: int
    account_id: int | None = Field(None, description="Required unless requisition_id is given")
    requisition_id: int | None = None
    director_id: int | None = None
    shift_id: int | None = None
    days: list[Day] | None = None
    start_date: date
    end_date: date | None = None
    employment_type: Employment | None = None
    pay_rate: float | None = Field(None, ge=0)
    bill_rate: float | None = Field(None, ge=0)
    comment: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def check(self) -> PlacementCreate:
        if not self.account_id and not self.requisition_id:
            raise ValueError("Choose an account or a requisition")
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("End date must be on or after the start date")
        return self


class PlacementUpdate(Strict):
    director_id: int | None = None
    shift_id: int | None = None
    days: list[Day] | None = None
    start_date: date | None = None
    end_date: date | None = None
    employment_type: Employment | None = None
    pay_rate: float | None = Field(None, ge=0)
    bill_rate: float | None = Field(None, ge=0)
    comment: str | None = Field(None, max_length=500)


class StatusChange(Strict):
    to_status: PlacementStatus
    reason: str | None = Field(None, max_length=255)


class RenewalChange(Strict):
    stage: RenewalStage
    new_end_date: date | None = Field(None, description="Required when stage is 'Tech signed' (the extension)")


class RequisitionCreate(Strict):
    account_id: int
    req_type: Literal["New", "Replacement"] = "New"
    replaces_technician_id: int | None = None
    shift_id: int | None = None
    days: list[Day] | None = None
    weekend: bool = False
    on_call: bool = False
    scheduling_notes: str | None = Field(None, max_length=2000)
    employment_type: Employment | None = None
    stipend_mi: float | None = Field(None, ge=0)
    stipend_housing: float | None = Field(None, ge=0)
    hourly_rate: float | None = Field(None, ge=0)
    requested_start: date | None = None


class RequisitionUpdate(Strict):
    shift_id: int | None = None
    days: list[Day] | None = None
    weekend: bool | None = None
    on_call: bool | None = None
    scheduling_notes: str | None = None
    employment_type: Employment | None = None
    stipend_mi: float | None = None
    stipend_housing: float | None = None
    hourly_rate: float | None = None
    requested_start: date | None = None
    status: Literal["Open", "Filled", "Cancelled"] | None = None


class LeadCreate(Strict):
    full_name: str = Field(min_length=2, max_length=150)
    phone: str | None = None
    email: EmailStr | None = None
    home_city: str | None = None
    home_state: str | None = None
    stage: LeadStage = "Contacted"
    hire_type: Employment | None = None
    available_from: date | None = None
    available_until: date | None = None
    source: str | None = Field(None, max_length=40)
    recruiter_id: int | None = None
    requisition_id: int | None = None
    note: str | None = Field(None, max_length=2000)

    _s = field_validator("home_state")(classmethod(lambda cls, v: _state(v)))
    _p = field_validator("phone")(classmethod(lambda cls, v: _phone(v)))


class LeadStageChange(Strict):
    stage: LeadStage


class OnboardingCreate(Strict):
    technician_id: int
    account_id: int | None = None
    requisition_id: int | None = None
    recruiter_id: int | None = None
    start_date: date | None = None
    employment_type: Employment | None = None
    note: str | None = Field(None, max_length=2000)


class OnboardingUpdate(Strict):
    status: OnbStatus | None = None
    background: CheckStatus | None = None
    medical: CheckStatus | None = None
    competency: CheckStatus | None = None
    scheduled_on: date | None = None
    start_date: date | None = None
    note: str | None = None


class NudgeRequest(Strict):
    subject: str | None = Field(None, max_length=200)
    message: str | None = Field(None, max_length=4000, description="Plain text. Omit to use the standard template")


class RdoCreate(Strict):
    technician_id: int
    start_date: date
    end_date: date
    reason: str | None = Field(None, max_length=200)

    @model_validator(mode="after")
    def check(self) -> RdoCreate:
        if self.end_date < self.start_date:
            raise ValueError("Days off must end on or after the first day")
        if (self.end_date - self.start_date).days > 60:
            raise ValueError("Log at most 60 days at once")
        return self


class NoteCreate(Strict):
    entity_type: Literal["technician", "placement", "account", "requisition", "lead"]
    entity_id: int
    body: str = Field(min_length=1, max_length=4000)


class CredentialUpdate(Strict):
    status: Literal["Pending", "Complete", "Expired", "Waived"] | None = None
    completed_on: date | None = None
    expires_on: date | None = None
    number: str | None = Field(None, max_length=80)
    document_id: int | None = None


class AccountIn(Strict):
    name: str = Field(min_length=2, max_length=200)
    address: str | None = None
    city: str | None = None
    state: str | None = None
    zip: str | None = Field(None, pattern=r"^\d{5}(-\d{4})?$")
    phone: str | None = None
    target_headcount: int = Field(0, ge=0)
    open_slots: int = Field(0, ge=0)
    facility_deadline: date | None = None
    archived: bool = False
    notes: str | None = None
    requirement_ids: list[int] | None = None

    _s = field_validator("state")(classmethod(lambda cls, v: _state(v)))
    _p = field_validator("phone")(classmethod(lambda cls, v: _phone(v)))


class ContactIn(Strict):
    name: str
    title: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    is_primary: bool = False
    receives_renewals: bool = True

    _p = field_validator("phone")(classmethod(lambda cls, v: _phone(v)))
