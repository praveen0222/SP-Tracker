"""Assistant chat: sessions, messages, and confirmation of the changes it prepares."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import actions, agent
from app.ai.tools import tool_catalog
from app.core.config import get_settings
from app.core.deps import require
from app.core.rbac import Actor
from app.db.session import get_db
from app.domain.errors import NotFound
from app.models import ChatSession, PendingAction

router = APIRouter(prefix="/assistant", tags=["assistant"])
USE = require("assistant.use")


def _assistant(actor: Actor = Depends(USE)) -> Actor:
    return Actor(user=actor.user, channel="assistant")


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=20000)  # the real limit (AI_MAX_INPUT_CHARS) gives a friendly error
    session_id: int | None = None
    page: str | None = Field(None, max_length=120, description="Route the user is looking at, for context")


@router.get("/status")
def status(actor: Actor = Depends(_assistant)) -> dict:
    s = get_settings()
    return {"enabled": s.ai_configured, "model": s.azure_openai_deployment,
            "services": [{"name": n, "description": d, "changes_data": w} for n, d, w in tool_catalog(actor)]}


@router.post("/messages")
def send(data: MessageIn, actor: Actor = Depends(_assistant), db: Session = Depends(get_db)) -> dict:
    r = agent.chat(db, actor, data.text, data.session_id, data.page)
    return {"session_id": r.session_id, "message": {"id": r.message_id, "role": "assistant", "html": r.html,
                                                    "actions": r.actions, "blocked": r.blocked},
            "tools_used": r.tools_used}


@router.get("/sessions")
def sessions(actor: Actor = Depends(_assistant), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(ChatSession).where(ChatSession.user_id == actor.user.id)
                      .order_by(ChatSession.updated_at.desc()).limit(30))
    return [{"id": s.id, "title": s.title, "updated_at": s.updated_at.isoformat()} for s in rows]


@router.get("/sessions/{sid}")
def session(sid: int, actor: Actor = Depends(_assistant), db: Session = Depends(get_db)) -> dict:
    return {"id": sid, "messages": agent.session_messages(db, actor, sid)}


@router.delete("/sessions/{sid}", status_code=204)
def delete_session(sid: int, actor: Actor = Depends(_assistant), db: Session = Depends(get_db)) -> None:
    s = db.get(ChatSession, sid)
    if s is None or s.user_id != actor.user.id:
        raise NotFound("Conversation", sid)
    db.delete(s)
    db.commit()


@router.get("/actions/{aid}")
def get_action(aid: int, actor: Actor = Depends(_assistant), db: Session = Depends(get_db)) -> dict:
    pa = db.get(PendingAction, aid)
    if pa is None or pa.user_id != actor.user.id:
        raise NotFound("Action", aid)
    return actions.pending_out(pa)


@router.get("/actions")
def pending(actor: Actor = Depends(_assistant), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(PendingAction).where(PendingAction.user_id == actor.user.id,
                                                  PendingAction.status == "pending")
                      .order_by(PendingAction.created_at.desc()).limit(20))
    return [actions.pending_out(pa) for pa in rows]


@router.post("/actions/{aid}/confirm")
def confirm(aid: int, actor: Actor = Depends(_assistant), db: Session = Depends(get_db)) -> dict:
    return actions.pending_out(actions.confirm(db, actor, aid))


@router.post("/actions/{aid}/cancel")
def cancel(aid: int, actor: Actor = Depends(_assistant), db: Session = Depends(get_db)) -> dict:
    return actions.pending_out(actions.cancel(db, actor, aid))
