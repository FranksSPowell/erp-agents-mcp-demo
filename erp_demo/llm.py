"""Model providers behind one small interface.

Configure with environment variables (see .env.example):
  LLM_PROVIDER  offline | anthropic | openai      (default: offline)
  LLM_MODEL     model id for the chosen provider  (required unless offline)
  LLM_API_KEY   API key for the chosen provider   (required unless offline or a local server)
  LLM_BASE_URL  optional; for "openai" any OpenAI-compatible endpoint works (Ollama, vLLM, Gemini...)

The "offline" provider is NOT a language model. It is a deterministic, rule-based baseline
so the whole pipeline (MCP server, routing, tool calls, evals) runs without any key.
Its scores are the floor the real model has to beat.
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


# Neutral message format used by the agents:
#   {"role": "user", "content": str}
#   {"role": "assistant", "content": str, "tool_calls": [ToolCall, ...]}
#   {"role": "tool", "results": [{"id": str, "name": str, "content": str, "is_error": bool}]}


class LLM:
    name = "base"
    model = ""

    def chat(self, system: str, messages: list[dict], tools: list[dict] | None = None,
             purpose: str = "specialist") -> LLMResponse:  # pragma: no cover - interface
        raise NotImplementedError


def _post(url: str, headers: dict[str, str], body: dict, timeout: float = 90.0, retries: int = 2) -> dict:
    data = json.dumps(body).encode()
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers={"content-type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 529) and attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            raise RuntimeError(f"LLM request failed ({exc.code}): {exc.read()[:500]!r}") from exc
    raise RuntimeError("unreachable")


class AnthropicLLM(LLM):
    name = "anthropic"

    def __init__(self, model: str, api_key: str, base_url: str | None = None, max_tokens: int = 1024):
        self.model, self.api_key, self.max_tokens = model, api_key, max_tokens
        self.base_url = (base_url or "https://api.anthropic.com").rstrip("/")

    def chat(self, system, messages, tools=None, purpose="specialist"):
        msgs: list[dict] = []
        for m in messages:
            if m["role"] == "user":
                msgs.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant":
                blocks: list[dict] = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for tc in m.get("tool_calls", []):
                    blocks.append({"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.args})
                msgs.append({"role": "assistant", "content": blocks})
            elif m["role"] == "tool":
                msgs.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": r["id"], "content": r["content"], "is_error": r.get("is_error", False)}
                    for r in m["results"]]})
        body: dict[str, Any] = {"model": self.model, "max_tokens": self.max_tokens, "system": system, "messages": msgs}
        if tools:
            body["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]} for t in tools]
        out = _post(f"{self.base_url}/v1/messages",
                    {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}, body)
        resp = LLMResponse(input_tokens=out.get("usage", {}).get("input_tokens", 0),
                           output_tokens=out.get("usage", {}).get("output_tokens", 0))
        for b in out.get("content", []):
            if b["type"] == "text":
                resp.text += b["text"]
            elif b["type"] == "tool_use":
                resp.tool_calls.append(ToolCall(b["id"], b["name"], b.get("input") or {}))
        return resp


class OpenAICompatibleLLM(LLM):
    name = "openai"

    def __init__(self, model: str, api_key: str, base_url: str | None = None, max_tokens: int = 1024):
        self.model, self.api_key, self.max_tokens = model, api_key, max_tokens
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")

    def chat(self, system, messages, tools=None, purpose="specialist"):
        msgs: list[dict] = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "user":
                msgs.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant":
                entry: dict[str, Any] = {"role": "assistant", "content": m.get("content") or None}
                if m.get("tool_calls"):
                    entry["tool_calls"] = [{"id": tc.id, "type": "function",
                                            "function": {"name": tc.name, "arguments": json.dumps(tc.args)}}
                                           for tc in m["tool_calls"]]
                msgs.append(entry)
            elif m["role"] == "tool":
                for r in m["results"]:
                    msgs.append({"role": "tool", "tool_call_id": r["id"], "content": r["content"]})
        body: dict[str, Any] = {"model": self.model, "messages": msgs, "max_tokens": self.max_tokens}
        if tools:
            body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                               "parameters": t["input_schema"]}} for t in tools]
        headers = {"authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        out = _post(f"{self.base_url}/chat/completions", headers, body)
        msg = out["choices"][0]["message"]
        usage = out.get("usage") or {}
        resp = LLMResponse(text=msg.get("content") or "", input_tokens=usage.get("prompt_tokens", 0),
                           output_tokens=usage.get("completion_tokens", 0))
        for tc in msg.get("tool_calls") or []:
            args = tc["function"].get("arguments") or "{}"
            resp.tool_calls.append(ToolCall(tc["id"], tc["function"]["name"], json.loads(args) if isinstance(args, str) else args))
        return resp


def from_env() -> LLM:
    provider = os.environ.get("LLM_PROVIDER", "offline").strip().lower()
    if provider == "offline":
        from .offline import OfflineBaseline
        return OfflineBaseline()
    model = os.environ.get("LLM_MODEL", "").strip()
    if not model:
        raise SystemExit("Set LLM_MODEL to a model id for the provider you chose (see .env.example).")
    key = os.environ.get("LLM_API_KEY", "").strip()
    base = os.environ.get("LLM_BASE_URL") or None
    if provider == "anthropic":
        if not key:
            raise SystemExit("Set LLM_API_KEY for the anthropic provider.")
        return AnthropicLLM(model, key, base)
    if provider == "openai":
        return OpenAICompatibleLLM(model, key, base)
    raise SystemExit(f"Unknown LLM_PROVIDER {provider!r}. Use offline, anthropic or openai.")
