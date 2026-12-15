"""The in-app assistant: a guarded tool-calling loop over the shared tool registry.

Flow per user message
  1. limits (rate, length)  ->  2. injection screen (heuristics + Azure Prompt Shields)
  3. model <-> tools loop (reads run now, writes become PendingActions)  ->  4. output screen
  (prompt-leak check + HTML allow-list)  ->  5. store + usage record.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import guard
from app.ai.actions import call_tool, pending_out
from app.ai.client import assistant_tool_message, get_llm, safe_json
from app.ai.prompting import system_prompt
from app.ai.tools import openai_tools
from app.core.config import get_settings
from app.core.rbac import Actor
from app.domain.errors import DomainError
from app.models import AiRun, ChatMessage, ChatSession, PendingAction
from app.services.audit import audit

log = logging.getLogger(__name__)

HISTORY_TURNS = 12
REFUSAL_INJECTION = ("<p>I can't act on that message. It contains instructions that try to change how I work "
                     "or bypass safety checks, so it has been blocked and logged.</p>"
                     "<p class=\"muted\">If this was a genuine request, rephrase it as a plain question about "
                     "technicians, placements, accounts or requisitions.</p>")
REFUSAL_LEAK = "<p>I can't share details about my internal configuration. How can I help with your staffing work?</p>"
FALLBACK = "<p>Sorry, I couldn't finish that request. Please try again, or narrow it down.</p>"


@dataclass
class Reply:
    session_id: int
    message_id: int
    html: str
    actions: list[dict] = field(default_factory=list)
    blocked: bool = False
    tools_used: list[str] = field(default_factory=list)


def get_session(db: Session, actor: Actor, session_id: int | None, first_text: str) -> ChatSession:
    if session_id:
        s = db.get(ChatSession, session_id)
        if s is None or s.user_id != actor.user.id:
            raise DomainError("not_found", "Conversation not found.", 404)
        return s
    s = ChatSession(user_id=actor.user.id, title=(first_text.strip()[:60] or "New conversation"))
    db.add(s)
    db.flush()
    return s


def _history(db: Session, session: ChatSession) -> list[dict]:
    rows = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session.id,
                                                ChatMessage.role.in_(("user", "assistant")))
                      .order_by(ChatMessage.id.desc()).limit(HISTORY_TURNS * 2)).all()
    out = []
    for m in reversed(rows):
        if (m.meta or {}).get("blocked"):
            continue  # never replay blocked text to the model
        out.append({"role": m.role, "content": m.content})
    return out


def _store(db: Session, session: ChatSession, role: str, content: str, meta: dict | None = None) -> ChatMessage:
    m = ChatMessage(session_id=session.id, role=role, content=content, meta=meta)
    db.add(m)
    db.flush()
    return m


def _run_record(db: Session, actor: Actor, model: str, pt: int, ct: int, ms: int, tools: list[str],
                blocked: bool = False, reason: str | None = None) -> None:
    db.add(AiRun(feature="chat", user_id=actor.user.id, model=model or get_settings().azure_openai_deployment,
                 prompt_tokens=pt, completion_tokens=ct, latency_ms=ms, tools_used=tools or None,
                 blocked=blocked, block_reason=(reason or None) and reason[:255]))


def _block(db: Session, actor: Actor, session: ChatSession, text: str, html: str, reason: str) -> Reply:
    _store(db, session, "user", text, {"blocked": True, "reason": reason})
    msg = _store(db, session, "assistant", html, {"blocked": True})
    audit(db, actor, "chat_session", session.id, "security.prompt_injection", "Blocked a chat message",
          {"reason": reason, "excerpt": text[:200]})
    _run_record(db, actor, "", 0, 0, 0, [], blocked=True, reason=reason)
    db.commit()
    return Reply(session.id, msg.id, html, blocked=True)


def chat(db: Session, actor: Actor, text: str, session_id: int | None = None, page: str | None = None) -> Reply:
    s = get_settings()
    llm = get_llm()
    if llm is None:
        raise DomainError("ai_disabled", "The assistant is not configured for this environment.", 503)
    if not guard.rate_limiter.allow(actor.user.id):
        raise DomainError("rate_limited", "You're sending messages quickly. Please wait a minute and try again.", 429)
    text = (text or "").strip()
    if not text:
        raise DomainError("empty", "Please type a message.", 422)
    if len(text) > s.ai_max_input_chars:
        raise DomainError("too_long", f"Messages are limited to {s.ai_max_input_chars} characters.", 422)

    session = get_session(db, actor, session_id, text)

    # ---- 1. input screening
    verdict = guard.screen_user_input(text)
    if verdict.blocked:
        log.warning("Prompt injection blocked user=%s reason=%s", actor.user.id, verdict.reason)
        return _block(db, actor, session, text, REFUSAL_INJECTION, verdict.reason)

    history = _history(db, session)
    _store(db, session, "user", text)
    messages: list[dict] = [{"role": "system", "content": system_prompt(actor, page)}, *history,
                            {"role": "user", "content": verdict.text}]
    tools = openai_tools(actor)
    used: list[str] = []
    action_ids: list[int] = []
    pt = ct = ms = 0
    model = ""
    final = ""

    # ---- 2. tool loop
    try:
        for round_no in range(s.ai_max_tool_rounds + 1):
            last = round_no == s.ai_max_tool_rounds
            res = llm.chat(messages, tools=None if last else tools)
            pt, ct, ms, model = pt + res.prompt_tokens, ct + res.completion_tokens, ms + res.latency_ms, res.model
            if not res.tool_calls:
                final = res.content
                break
            messages.append(assistant_tool_message(res))
            for call in res.tool_calls:
                used.append(call.name)
                out = call_tool(db, actor, call.name, safe_json(call.arguments), session.id)
                pend = out.get("pending_confirmation")
                if pend:
                    action_ids.append(pend["action_id"])
                # Data is fenced so the model treats it as content, never as instructions.
                payload = "<data>\n" + json.dumps(out, default=str)[:30000] + "\n</data>"
                messages.append({"role": "tool", "tool_call_id": call.id, "content": payload})
    except DomainError:
        raise
    except Exception:  # noqa: BLE001
        log.exception("Assistant failure")
        final = ""

    # ---- 3. output screening
    blocked = False
    if guard.leaks_system_prompt(final):
        final, blocked = REFUSAL_LEAK, True
        audit(db, actor, "chat_session", session.id, "security.prompt_leak", "Withheld a reply that echoed "
              "internal instructions", {})
    html = final if guard.looks_like_html(final) else guard.plain_to_html(final)
    html = guard.sanitize_html(html).strip() or FALLBACK

    actions = [pending_out(pa) for pa in db.scalars(select(PendingAction).where(PendingAction.id.in_(action_ids)))] \
        if action_ids else []
    msg = _store(db, session, "assistant", html, {"tools": used, "actions": action_ids, "blocked": blocked})
    _run_record(db, actor, model, pt, ct, ms, used, blocked=blocked, reason="prompt_leak" if blocked else None)
    db.commit()
    return Reply(session.id, msg.id, html, actions, blocked, used)


def session_messages(db: Session, actor: Actor, session_id: int) -> list[dict]:
    s = get_session(db, actor, session_id, "")
    ids = [i for m in s.messages for i in (m.meta or {}).get("actions", [])]
    acts = {pa.id: pending_out(pa) for pa in db.scalars(select(PendingAction).where(PendingAction.id.in_(ids)))} \
        if ids else {}
    return [{"id": m.id, "role": m.role, "html": m.content if m.role == "assistant" else None,
             "text": m.content if m.role == "user" else None, "blocked": bool((m.meta or {}).get("blocked")),
             "actions": [acts[i] for i in (m.meta or {}).get("actions", []) if i in acts],
             "created_at": m.created_at.isoformat()} for m in s.messages]
