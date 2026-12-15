"""Running tools for the assistant / MCP, and the human-confirmation step for writes."""
from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.ai.guard import scrub_data
from app.ai.tools import REGISTRY
from app.core.config import get_settings
from app.core.rbac import Actor
from app.core.timeutil import now_utc
from app.domain.errors import DomainError
from app.models import PendingAction
from app.services.audit import audit


def _validation_message(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors()[:5])


def pending_out(pa: PendingAction) -> dict:
    return {"id": pa.id, "tool": pa.tool, "summary": pa.summary, "status": pa.status, "args": pa.args,
            "result": pa.result, "expires_at": pa.expires_at.isoformat()}


def call_tool(db: Session, actor: Actor, name: str, raw_args: dict, session_id: int | None = None) -> dict:
    """Validate and run a tool. Returns a JSON-able dict for the model. Writes become pending actions."""
    t = REGISTRY.get(name)
    if t is None:
        return {"error": f"Unknown service '{name}'."}
    if not actor.can(t.perm):
        return {"error": f"Your role cannot use '{name}'."}
    try:
        args = t.args.model_validate(raw_args or {})
    except ValidationError as exc:
        return {"error": f"Invalid input: {_validation_message(exc)}"}
    try:
        if not t.write:
            found: list[str] = []
            data = scrub_data(t.run(db, actor, args), found)
            out: dict[str, Any] = {"data": data}
            if found:
                out["notice"] = "Some record text was withheld because it looked like instructions."
            return out
        summary = t.summary(db, args) if t.summary else name  # summary also pre-checks business rules
        pa = PendingAction(user_id=actor.user.id, session_id=session_id, channel=actor.channel, tool=name,
                           args=json.loads(args.model_dump_json(exclude_unset=True)), summary=summary[:500],
                           expires_at=now_utc() + timedelta(minutes=get_settings().pending_action_ttl_minutes))
        db.add(pa)
        db.commit()
        return {"pending_confirmation": {"action_id": pa.id, "summary": pa.summary},
                "instruction_for_assistant": "Not done yet. Tell the user to review and confirm it."}
    except DomainError as exc:
        db.rollback()
        return {"error": exc.message, "code": exc.code}


def confirm(db: Session, actor: Actor, action_id: int) -> PendingAction:
    pa = db.get(PendingAction, action_id)
    if pa is None or pa.user_id != actor.user.id:
        raise DomainError("not_found", "That action was not found.", 404)
    if pa.status != "pending":
        raise DomainError("already_handled", f"That action is already {pa.status}.")
    if pa.expires_at.replace(tzinfo=pa.expires_at.tzinfo or now_utc().tzinfo) < now_utc():
        pa.status = "expired"
        db.commit()
        raise DomainError("expired", "That action expired. Ask the assistant to prepare it again.")
    t = REGISTRY[pa.tool]
    if not actor.can(t.perm):  # role may have changed since the action was prepared
        raise DomainError("forbidden", "Your role can no longer perform this action.", 403)
    try:
        result = t.run(db, actor, t.args.model_validate(pa.args))
        pa.status, pa.result = "done", result if isinstance(result, dict) else {"result": result}
        audit(db, actor, "assistant_action", pa.id, "confirmed", f"Confirmed: {pa.summary}", {"tool": pa.tool})
    except DomainError as exc:
        db.rollback()
        pa = db.get(PendingAction, action_id)
        pa.status, pa.result = "failed", {"error": exc.message, "code": exc.code}
    db.commit()
    return pa


def cancel(db: Session, actor: Actor, action_id: int) -> PendingAction:
    pa = db.get(PendingAction, action_id)
    if pa is None or pa.user_id != actor.user.id:
        raise DomainError("not_found", "That action was not found.", 404)
    if pa.status == "pending":
        pa.status = "cancelled"
        db.commit()
    return pa
