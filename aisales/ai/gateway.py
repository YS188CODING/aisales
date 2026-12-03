"""Pluggable language-model gateway.

Works with any OpenAI-compatible chat API (OpenAI, DeepSeek, Qwen, Azure,
local servers) via AI_BASE_URL / AI_API_KEY / AI_MODEL, or with Anthropic
Claude via ANTHROPIC_API_KEY. With no key configured, callers fall back to
simple rules so the CRM keeps working offline.
"""
from __future__ import annotations

import json
import os
import re

import httpx


class LLM:
    def __init__(self) -> None:
        self.anthropic_key = os.getenv("ANTHROPIC_API_KEY", "")
        self.key = os.getenv("AI_API_KEY", "")
        self.base = os.getenv("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.model = os.getenv("AI_MODEL", "claude-sonnet-5-5" if self.anthropic_key else "gpt-4o-mini")
        self.timeout = float(os.getenv("AI_TIMEOUT", "30"))

    @property
    def available(self) -> bool:
        return bool(self.anthropic_key or self.key)

    def json_chat(self, system: str, user: str) -> dict | None:
        """Ask for a JSON object. Returns None on any failure (caller falls back)."""
        if not self.available:
            return None
        try:
            if self.anthropic_key:
                r = httpx.post("https://api.anthropic.com/v1/messages", timeout=self.timeout,
                               headers={"x-api-key": self.anthropic_key,
                                        "anthropic-version": "2023-06-01",
                                        "content-type": "application/json"},
                               json={"model": self.model, "max_tokens": 1500, "system": system,
                                     "messages": [{"role": "user", "content": user}]})
                r.raise_for_status()
                text = "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")
            else:
                r = httpx.post(f"{self.base}/chat/completions", timeout=self.timeout,
                               headers={"Authorization": f"Bearer {self.key}"},
                               json={"model": self.model, "temperature": 0.1,
                                     "response_format": {"type": "json_object"},
                                     "messages": [{"role": "system", "content": system},
                                                  {"role": "user", "content": user}]})
                r.raise_for_status()
                text = r.json()["choices"][0]["message"]["content"]
            return _loads(text)
        except Exception:  # noqa: BLE001 - never block the sales rep on an AI failure
            return None


def _loads(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        out = json.loads(m.group(0))
        return out if isinstance(out, dict) else None
    except json.JSONDecodeError:
        return None


llm = LLM()
