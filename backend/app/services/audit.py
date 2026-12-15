from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.rbac import Actor
from app.models import AuditLog


def audit(db: Session, actor: Actor, entity_type: str, entity_id: int | None, action: str, summary: str,
          details: dict[str, Any] | None = None) -> None:
    """Server-written audit trail. Added to the caller's transaction (committed with the change itself)."""
    db.add(AuditLog(actor_id=actor.user.id if actor.user else None, actor=actor.label, channel=actor.channel,
                    entity_type=entity_type, entity_id=entity_id, action=action, summary=summary[:500],
                    details=details))
