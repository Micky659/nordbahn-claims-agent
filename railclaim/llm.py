"""One OpenAI-compatible chat call (DeepSeek by default), wrapped once per pipeline step by @cg.llm.

The step functions return plain dicts, so CalibraGate can store each response in the cassette and replay it
offline. The request hash covers model, messages, tools and parameters, so any prompt change makes the cassette
stale instead of silently replaying old answers."""

from __future__ import annotations

import os
import time
from typing import Any

import httpx

import calibragate as cg

BASE_URL = "https://api.deepseek.com"
MODEL = "deepseek-flash"

# Every request parameter is passed to @cg.llm too, so it is part of the cassette's request hash: changing any of
# them (or a prompt) makes the recorded run stale instead of silently replaying answers it no longer produces.
INTAKE = {"temperature": 0.3, "max_tokens": 400, "thinking": "disabled", "json_mode": True}
RESOLVER = {"temperature": 0.3, "max_tokens": 700, "thinking": "disabled"}
WRITER = {"temperature": 0.3, "max_tokens": 500, "thinking": "disabled"}

_client = httpx.Client(timeout=120)


def chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None, *, temperature: float,
         max_tokens: int, thinking: str = "disabled", json_mode: bool = False) -> dict[str, Any]:
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set (recording needs it; CI replays without it)")
    body: dict[str, Any] = {"model": MODEL, "messages": messages, "temperature": temperature,
                            "max_tokens": max_tokens, "thinking": {"type": thinking}}
    if tools:
        body["tools"] = tools
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    r: httpx.Response | None = None
    for attempt in range(6):
        try:
            r = _client.post(f"{BASE_URL}/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"})
            if r.status_code in (429, 500, 502, 503, 504) and attempt < 5:
                time.sleep(min(30, 2 ** attempt))
                continue
            r.raise_for_status()
            break
        except httpx.TransportError:
            if attempt == 5:
                raise
            time.sleep(min(30, 2 ** attempt))
    assert r is not None
    data = r.json()
    choice = data["choices"][0]
    msg = choice["message"]
    usage = data.get("usage") or {}
    cg.usage(usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
    return {
        "content": msg.get("content") or "",
        "tool_calls": [{"id": c["id"], "name": c["function"]["name"], "arguments": c["function"]["arguments"]}
                       for c in msg.get("tool_calls") or []],
        "finish_reason": choice.get("finish_reason"),
    }


@cg.llm(model=MODEL, provider="deepseek", step="intake", **INTAKE)
def intake_model(messages: list[dict[str, Any]]) -> dict[str, Any]:
    return chat(messages, **INTAKE)


@cg.llm(model=MODEL, provider="deepseek", step="resolver", **RESOLVER)
def resolver_model(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
    return chat(messages, tools=tools, **RESOLVER)


@cg.llm(model=MODEL, provider="deepseek", step="writer", **WRITER)
def writer_model(messages: list[dict[str, Any]]) -> dict[str, Any]:
    return chat(messages, **WRITER)
