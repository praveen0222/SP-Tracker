"""Role-based access. Every API route and every assistant/MCP tool declares the permission it needs."""
from __future__ import annotations

from dataclasses import dataclass, field

from app.models import User

PERMISSIONS: dict[str, set[str]] = {
    "read": {"admin", "recruiter", "director", "viewer", "finance"},
    "ops.write": {"admin", "recruiter"},  # technicians, placements, requisitions, pipeline, onboarding, RDO
    "renewal.decide": {"admin", "recruiter", "director"},
    "rates.view": {"admin", "finance"},  # pay/bill rates, stipends, termination reasons
    "notify.send": {"admin", "recruiter"},  # nudges, renewal emails
    "report.send": {"admin"},  # combined notifier report
    "admin": {"admin"},  # users, lists, settings, jobs
    "assistant.use": {"admin", "recruiter", "director", "viewer", "finance"},
}


def can(user: User, perm: str) -> bool:
    return user.is_active and user.role in PERMISSIONS.get(perm, set())


@dataclass
class Actor:
    """Who is acting and through which channel. Passed to services so the audit log is server-written."""
    user: User | None
    channel: str = "web"  # web | assistant | mcp | system
    extra: dict = field(default_factory=dict)

    @property
    def label(self) -> str:
        return self.user.email if self.user else "system"

    def can(self, perm: str) -> bool:
        return self.user is None or can(self.user, perm)  # system jobs have full rights


SYSTEM = Actor(user=None, channel="system")
