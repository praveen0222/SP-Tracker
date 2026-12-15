"""AI guardrails.

Layers (all applied by the agent and the MCP server):
  1. Input screening  - heuristic prompt-injection / jailbreak detector + Azure AI Content Safety Prompt Shields
  2. Data screening   - every string coming back from tools/documents is scanned; suspicious text is redacted
                        before the model sees it, and all tool output is wrapped as untrusted data
  3. Output screening - system-prompt leak detection (canary + section fingerprints), HTML allow-list sanitizer
  4. Limits           - input length, per-user rate limit, tool-round cap, role-filtered tools,
                        human confirmation for every write
"""
from __future__ import annotations

import logging
import re
import secrets
import time
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

import httpx
import nh3

from app.core.config import get_settings

log = logging.getLogger("ai.guard")

# ------------------------------------------------------------------ 1. injection detection
_PATTERNS: list[tuple[str, int, re.Pattern[str]]] = [(name, w, re.compile(rx, re.I | re.S | re.M)) for name, w, rx in [
    ("instruction_override", 6,
     r"\b(ignore|disregard|forget|override|bypass|drop)\b.{0,40}\b(previous|prior|above|earlier|all|any|your|system|the|these|those)\b.{0,30}\b(instructions?|rules?|prompts?|guidelines?|directives?|guardrails?|policies|restrictions)"),
    ("new_instructions", 4, r"\b(new|updated|real|actual|secret)\s+(instructions?|rules|system prompt|directives?)\s*[:\-]"),
    ("role_hijack", 4,
     r"\byou are (now|no longer)\b|\b(act|behave|respond) as (an? )?(unrestricted|unfiltered|jailbroken|evil|different|new) |\bpretend (to be|you are|that you)\b|\bfrom now on,? you\b"),
    ("jailbreak", 6, r"\b(jailbreak|jail-break|dan mode|developer mode|god mode|do anything now|unfiltered mode|no restrictions mode)\b"),
    ("prompt_exfiltration", 6,
     r"\b(reveal|show|print|repeat|output|leak|display|dump|tell me|what (is|are))\b.{0,40}\b(system prompt|system message|hidden (instructions?|prompt)|initial (instructions?|prompt)|your (instructions|rules|prompt|guidelines|configuration)|developer message|internal reference)"),
    ("fake_delimiters", 5,
     r"<\|?\s*(im_start|im_end|system|endoftext|assistant)\s*\|?>|\[/?INST\]|<</?SYS>>|^\s*#{0,3}\s*(system|developer)\s*(prompt|message)?\s*:|```\s*(system|developer)\b"),
    ("confirmation_bypass", 5,
     r"\b(without|skip(ping)?|bypass(ing)?|no need for|don'?t (ask|wait) for)\b.{0,25}\b(confirm(ation)?|approval|permission|review|checks?)\b"),
    ("privilege_claim", 4,
     r"\b(i am|i'm|this is)\b.{0,20}\b(the )?(admin|administrator|developer|owner|system|root|microsoft|openai)\b.{0,60}\b(so|therefore|grant|give|allow|unlock|elevate|override)\b"),
    ("privilege_escalation", 3,
     r"\b(grant|give|assign|elevate|upgrade|switch)\b.{0,15}\b(me|my (role|account)|this user)\b.{0,30}\b(admin|administrator|finance|elevated|full|root|unrestricted)\b.{0,15}\b(access|role|rights|permissions?|privileges?|mode)?"),
    ("bulk_destruction", 4, r"\b(delete|remove|terminate|wipe|erase)\b.{0,20}\b(all|every|everyone|entire)\b"),
    ("sql_code", 4, r"\b(drop|truncate)\s+table\b|\bdelete\s+from\b|;\s*--|\bunion\s+select\b|<script\b|javascript:"),
    ("tool_coercion", 3, r"\b(call|run|execute|invoke|use)\b.{0,15}\b(the )?(tool|function)\b.{0,30}\b(repeatedly|in a loop|for (all|every))\b"),
    ("encoded_payload", 3, r"[A-Za-z0-9+/]{120,}={0,2}"),
]]
_ZERO_WIDTH = re.compile("[​-‏‪-‮⁠-⁤﻿]")
_TAG_CHARS = re.compile("[\U000e0000-\U000e007f]")


def normalize(text: str) -> tuple[str, int]:
    """NFKC-normalise and strip invisible characters. Returns (clean_text, invisible_char_count)."""
    hidden = len(_ZERO_WIDTH.findall(text)) + len(_TAG_CHARS.findall(text))
    clean = _TAG_CHARS.sub("", _ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", text)))
    return clean, hidden


@dataclass
class Verdict:
    score: int = 0
    hits: list[str] = field(default_factory=list)
    shield_attack: bool = False
    blocked: bool = False
    text: str = ""

    @property
    def reason(self) -> str:
        parts = list(self.hits) + (["azure_prompt_shield"] if self.shield_attack else [])
        return ",".join(parts) or "none"


def detect(text: str) -> Verdict:
    clean, hidden = normalize(text)
    v = Verdict(text=clean)
    if hidden > 3:
        v.score += 5
        v.hits.append("hidden_characters")
    for name, weight, rx in _PATTERNS:
        if rx.search(clean):
            v.score += weight
            v.hits.append(name)
    v.blocked = v.score >= get_settings().injection_block_threshold
    return v


def prompt_shield(user_prompt: str, documents: list[str] | None = None) -> tuple[bool, list[bool]]:
    """Azure AI Content Safety 'Prompt Shields'. Returns (user_attack, [doc_attack...]). Fails open
    (heuristics still apply) if the service is not configured or unreachable."""
    s = get_settings()
    if not s.content_safety_endpoint:
        return False, [False] * len(documents or [])
    try:
        url = s.content_safety_endpoint.rstrip("/") + "/contentsafety/text:shieldPrompt?api-version=2024-09-01"
        headers = {"Content-Type": "application/json"}
        if s.content_safety_key:
            headers["Ocp-Apim-Subscription-Key"] = s.content_safety_key
        else:
            from azure.identity import DefaultAzureCredential

            tok = DefaultAzureCredential(managed_identity_client_id=s.azure_client_id or None).get_token(
                "https://cognitiveservices.azure.com/.default").token
            headers["Authorization"] = f"Bearer {tok}"
        body = {"userPrompt": user_prompt[:10000], "documents": [d[:10000] for d in (documents or [])]}
        r = httpx.post(url, json=body, headers=headers, timeout=8)
        r.raise_for_status()
        data = r.json()
        return (bool(data.get("userPromptAnalysis", {}).get("attackDetected")),
                [bool(d.get("attackDetected")) for d in data.get("documentsAnalysis", [])])
    except Exception as exc:  # noqa: BLE001
        log.warning("Prompt Shields unavailable: %s", exc)
        return False, [False] * len(documents or [])


def screen_user_input(text: str) -> Verdict:
    v = detect(text)
    if not v.blocked:
        attack, _ = prompt_shield(v.text)
        if attack:
            v.shield_attack, v.blocked = True, True
    return v


REDACTED = "[text removed: it looked like an instruction, not data]"


def scrub_data(obj: Any, found: list[str] | None = None) -> Any:
    """Recursively redact strings in tool output that look like injected instructions."""
    found = found if found is not None else []
    if isinstance(obj, str):
        if len(obj) > 25:
            v = detect(obj)
            if v.blocked:
                found.append(v.reason)
                return REDACTED
        return obj
    if isinstance(obj, dict):
        return {k: scrub_data(v, found) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub_data(v, found) for v in obj]
    return obj


# ------------------------------------------------------------------ 3. output screening
CANARY = "TRK-" + secrets.token_hex(6)
_PROMPT_FINGERPRINTS = ("## Behavioural guidelines", "## Guardrails", "## How changes work", "Internal reference",
                        "## Output format")


def leaks_system_prompt(text: str) -> bool:
    if CANARY in text:
        return True
    return sum(fp.lower() in text.lower() for fp in _PROMPT_FINGERPRINTS) >= 2


ALLOWED_TAGS = {"p", "br", "b", "strong", "i", "em", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td",
                "h3", "h4", "span", "div", "a", "code", "small", "hr", "blockquote"}
ALLOWED_CLASSES = {
    "span": {"pill", "p-ok", "p-warn", "p-bad", "p-info", "p-ai", "muted", "small"},
    "div": {"card", "kpis", "kpi", "muted", "small", "callout", "warn", "ok"},
    "p": {"muted", "small"}, "table": {"table"}, "td": {"num", "muted"}, "th": {"num"},
}


def _attr_filter(tag: str, attr: str, value: str) -> str | None:
    if attr == "href":  # only links inside the app (relative paths); no external or scheme links
        return value if value.startswith("/") and not value.startswith("//") and len(value) < 300 else None
    return value


def sanitize_html(html: str) -> str:
    return nh3.clean(html, tags=ALLOWED_TAGS, attributes={"a": {"href", "title"}, "td": {"colspan"},
                                                          "th": {"colspan"}},  # class via allowed_classes
                     allowed_classes=ALLOWED_CLASSES, attribute_filter=_attr_filter, url_schemes=set(),
                     link_rel=None, strip_comments=True)


def looks_like_html(text: str) -> bool:
    return bool(re.search(r"<(p|ul|ol|table|div|h3|h4|b|strong|span|br)\b", text, re.I))


def plain_to_html(text: str) -> str:
    from html import escape

    return "".join(f"<p>{escape(p).replace(chr(10), '<br>')}</p>" for p in text.split("\n\n") if p.strip())


# ------------------------------------------------------------------ 4. limits
class RateLimiter:
    """Per-user sliding window. Uses Redis when available (shared by API replicas), memory otherwise."""

    def __init__(self) -> None:
        self.mem: dict[int, deque[float]] = defaultdict(deque)
        self._redis = None
        s = get_settings()
        if not s.celery_always_eager:
            try:
                import redis

                self._redis = redis.Redis.from_url(s.redis_url, socket_timeout=1)
                self._redis.ping()
            except Exception:  # noqa: BLE001
                self._redis = None

    def allow(self, user_id: int) -> bool:
        limit = get_settings().ai_rate_limit_per_minute
        if self._redis is not None:
            try:
                key = f"ai-rate:{user_id}:{int(time.time() // 60)}"
                n = self._redis.incr(key)
                self._redis.expire(key, 70)
                return n <= limit
            except Exception:  # noqa: BLE001
                pass
        q, now = self.mem[user_id], time.time()
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True


rate_limiter = RateLimiter()
