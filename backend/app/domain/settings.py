"""Admin-editable settings stored in the DB (thresholds, notifier configuration)."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from sqlalchemy.orm import Session

from app.models import Setting

DEFAULTS: dict[str, Any] = {
    "thresholds": {"critical": 21, "urgent": 40, "warning": 50, "competency_urgent": 30,
                   "competency_warning": 60, "past_end_grace_days": 7},
    "notifier": {
        "auto_send": False,  # also gated by NOTIFIER_ENABLED / NOTIFIER_AUTO_SEND in env
        "frequency": "daily",  # daily | weekly
        "weekday": 0,  # 0 = Monday (weekly only)
        "hour": 7,  # local hour (APP_TIMEZONE)
        "recipients": [],  # e-mail addresses
        "recipient_roles": ["admin"],  # active users with these roles also receive it
        "send_combined": True,  # the full report to the recipients above
        "send_to_directors": False,  # each director: only their own placements, accounts and people
        "send_to_recruiters": False,  # each recruiter: only the hires and candidates assigned to them
        "sections": {"expiring": True, "past_end": True, "renewals": True, "onboarding": True,
                     "credentials": True, "requisitions": True},
        "last_sent_on": None,
    },
}


def get_setting(db: Session, key: str) -> Any:
    row = db.get(Setting, key)
    base = deepcopy(DEFAULTS.get(key))
    if row is None:
        return base
    if isinstance(base, dict) and isinstance(row.value, dict):
        base.update(row.value)
        return base
    return row.value


def set_setting(db: Session, key: str, value: Any) -> Any:
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=value))
    else:
        row.value = value
    return value


def thresholds(db: Session) -> dict[str, int]:
    return get_setting(db, "thresholds")
