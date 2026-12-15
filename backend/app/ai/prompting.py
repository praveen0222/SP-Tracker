"""Builds the personalised system prompt for a user."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from app.ai.guard import CANARY
from app.ai.tools import tool_catalog
from app.core.config import get_settings
from app.core.rbac import PERMISSIONS, Actor
from app.core.timeutil import tz

_env = Environment(loader=FileSystemLoader(Path(__file__).parent / "prompts"), undefined=StrictUndefined,
                   autoescape=False, trim_blocks=True, lstrip_blocks=True)

ROLE_LABEL = {"admin": "Administrator", "recruiter": "Recruiter", "director": "Regional director",
              "viewer": "Viewer (read-only)", "finance": "Finance"}
ROLE_FOCUS = {
    "admin": "They oversee all accounts, users and settings; favour complete answers that flag risks.",
    "recruiter": "They fill requisitions, onboard new hires and manage placements; favour next actions.",
    "director": "They own a region and decide renewals; favour renewal status and contracts ending soon.",
    "viewer": "They can only read data; do not offer to make changes.",
    "finance": "They focus on headcount and contract dates; they may read rates in the app, but never through you.",
}
PERM_TEXT = {"read": "read staffing data", "ops.write": "prepare changes to technicians, placements, "
             "requisitions, candidates, onboarding and days off", "renewal.decide": "move renewals and extend contracts",
             "notify.send": "e-mail nudges and renewal requests", "report.send": "send the combined staffing report",
             "admin": "administer users and settings"}


def system_prompt(actor: Actor, page: str | None = None) -> str:
    u = actor.user
    prefs = (u.preferences or {}) if u else {}
    perms = [PERM_TEXT[p] for p in PERM_TEXT if u and u.role in PERMISSIONS[p]]
    now = datetime.now(tz())
    return _env.get_template("system.md").render(
        app_name=get_settings().app_name,
        user={"name": u.name, "first_name": u.name.split()[0], "role_label": ROLE_LABEL.get(u.role, u.role)},
        role_focus=ROLE_FOCUS.get(u.role, ""),
        permissions="; ".join(perms) or "read staffing data",
        tone=prefs.get("tone", "professional"), detail=prefs.get("detail", "concise"),
        today_long=now.strftime("%A, %B %d, %Y"), timezone=get_settings().app_timezone,
        page=(page or "")[:120] or None, tools=tool_catalog(actor),
        can_report=u.role in PERMISSIONS["report.send"], canary=CANARY)
