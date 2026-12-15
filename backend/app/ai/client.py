"""Azure OpenAI (GPT-5) client. Uses an API key when set, otherwise Entra ID (managed identity).
Wrapped behind a tiny interface so tests can inject a fake model."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

from app.core.config import get_settings


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass
class LLMResult:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    model: str = ""


class LLM(Protocol):
    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             response_format: dict | None = None, deployment: str | None = None) -> LLMResult: ...


class AzureGPT:
    def __init__(self) -> None:
        from openai import AzureOpenAI

        s = get_settings()
        kwargs: dict[str, Any] = {"azure_endpoint": s.azure_openai_endpoint, "api_version": s.azure_openai_api_version,
                                  "timeout": 90, "max_retries": 2}
        if s.azure_openai_api_key:
            kwargs["api_key"] = s.azure_openai_api_key
        else:
            from azure.identity import DefaultAzureCredential, get_bearer_token_provider

            cred = DefaultAzureCredential(managed_identity_client_id=s.azure_client_id or None)
            kwargs["azure_ad_token_provider"] = get_bearer_token_provider(
                cred, "https://cognitiveservices.azure.com/.default")
        self.client = AzureOpenAI(**kwargs)

    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             response_format: dict | None = None, deployment: str | None = None) -> LLMResult:
        s = get_settings()
        model = deployment or s.azure_openai_deployment
        kwargs: dict[str, Any] = {"model": model, "messages": messages, "max_completion_tokens": 6000,
                                  "reasoning_effort": s.ai_reasoning_effort}
        if tools:
            kwargs.update(tools=tools, tool_choice="auto")
        if response_format:
            kwargs["response_format"] = response_format
        t0 = time.monotonic()
        r = self.client.chat.completions.create(**kwargs)
        msg = r.choices[0].message
        calls = [ToolCall(id=tc.id, name=tc.function.name, arguments=tc.function.arguments or "{}")
                 for tc in (msg.tool_calls or []) if getattr(tc, "function", None)]
        usage = r.usage
        return LLMResult(content=msg.content or "", tool_calls=calls,
                         prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                         completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                         latency_ms=int((time.monotonic() - t0) * 1000), model=model)


_override: LLM | None = None


def set_llm(llm: LLM | None) -> None:
    """Tests (or alternative providers) can replace the model."""
    global _override
    _override = llm
    get_llm.cache_clear()


@lru_cache
def get_llm() -> LLM | None:
    if _override is not None:
        return _override
    return AzureGPT() if get_settings().ai_configured else None


def assistant_tool_message(result: LLMResult) -> dict:
    return {"role": "assistant", "content": result.content or None,
            "tool_calls": [{"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
                           for c in result.tool_calls]}


def safe_json(text: str) -> dict:
    try:
        v = json.loads(text or "{}")
        return v if isinstance(v, dict) else {}
    except json.JSONDecodeError:
        return {}
