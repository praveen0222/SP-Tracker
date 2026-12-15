from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from app.core.config import get_settings


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().app_timezone)


def now_utc() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    """Business 'today' in the configured US time zone (not the server's UTC date)."""
    return datetime.now(tz()).date()


def us_date(d: date | None) -> str:
    return d.strftime("%m/%d/%Y") if d else "—"
