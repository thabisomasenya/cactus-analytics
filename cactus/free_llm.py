"""Free cloud models through any OpenAI-compatible API (Groq, Google Gemini, OpenRouter, ...).

Use it to try the agents before buying Claude credits. Free models follow JSON and tool
instructions less reliably than Claude, so every reply is repaired against its schema
before the agents use it.

Free tiers usually allow the provider to keep and learn from what you send. Use them
with sample or public data, not client data.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any

import openai

from . import config
from .llm import LLMError, UsageMeter

PROVIDERS = {
    # name: (base_url, key env var, default model)
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "openai/gpt-oss-120b"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY", "gemini-3.8-flash"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "openai/gpt-oss-120b:free"),
    "custom": (os.getenv("CACTUS_FREE_BASE_URL", ""), "CACTUS_FREE_API_KEY", os.getenv("CACTUS_FREE_MODEL", "")),
}


@dataclass(frozen=True)
class FreeSettings:
    provider: str
    base_url: str
    api_key: str
    model: str
    analyst_model: str


def detect() -> FreeSettings | None:
    """Pick a free provider from the environment, or None if no free key is set."""
    wanted = os.getenv("CACTUS_PROVIDER", "auto").lower()
    if os.getenv("CACTUS_OFFLINE") == "1" or wanted in ("offline", "claude"):
        return None
    order = [wanted] if wanted in PROVIDERS else ["groq", "gemini", "openrouter", "custom"]
    for name in order:
        base_url, key_env, default_model = PROVIDERS[name]
        key = os.getenv(key_env, "")
        if key and base_url:
            model = os.getenv("CACTUS_FREE_MODEL") or default_model
            return FreeSettings(name, base_url, key, model, os.getenv("CACTUS_FREE_MODEL_ANALYST") or model)
    return None


def _extract_json(text: str) -> Any:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    if start < 0:
        raise ValueError("no JSON found")
    depth, in_str, esc = 0, False, False
    for i, ch in enumerate(text[start:], start):
        if in_str:
            esc = ch == "\\" and not esc
            if ch == '"' and not esc:
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
    raise ValueError("unterminated JSON")


class FreeLLM:
    kind = "openai"

    def __init__(self, settings: FreeSettings, meter: UsageMeter | None = None, client: Any = None):
        self.settings = settings
        self.meter = meter or UsageMeter()
        self.client = client or openai.OpenAI(base_url=settings.base_url, api_key=settings.api_key,
                                              max_retries=5, timeout=120)

    @property
    def label(self) -> str:
        return f"{self.settings.provider} ({self.settings.model})"

    def model_for(self, agent: str) -> str:
        return self.settings.analyst_model if agent == "Analyst" else self.settings.model

    def _chat(self, agent: str, settings: config.AgentSettings, **kwargs: Any):
        model = self.model_for(agent)
        try:
            # Free tiers count max_tokens against a small per-minute budget, so keep it modest.
            max_tokens = min(settings.max_tokens, int(os.getenv("CACTUS_FREE_MAX_TOKENS", "3000")))
            resp = self.client.chat.completions.create(model=model, max_tokens=max_tokens, **kwargs)
        except openai.AuthenticationError as e:
            raise LLMError(f"{self.settings.provider} rejected the API key.") from e
        except openai.RateLimitError as e:
            raise LLMError(f"{self.settings.provider} free tier limit reached. Wait a minute and try again, "
                           "or try again tomorrow if the daily limit is used up.") from e
        except openai.NotFoundError as e:
            raise LLMError(f"{self.settings.provider} has no model '{model}'. Set CACTUS_FREE_MODEL.") from e
        except openai.APIStatusError as e:
            raise LLMError(f"{self.settings.provider} error {e.status_code}: {e.message}") from e
        except openai.APIConnectionError as e:
            raise LLMError(f"Could not reach {self.settings.provider}.") from e
        usage = getattr(resp, "usage", None)
        self.meter.add_free(agent, getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0)
        return resp

    def json(self, agent: str, settings: config.AgentSettings, system: str, prompt: str,
             schema: dict[str, Any]) -> dict[str, Any]:
        instructions = (system + "\n\nReply with one JSON object only, no other text, matching this JSON schema. "
                        "Use null for fields that do not apply.\n" + json.dumps(schema))
        messages = [{"role": "system", "content": instructions}, {"role": "user", "content": prompt}]
        last_error = ""
        for attempt in range(2):
            kwargs: dict[str, Any] = {"messages": messages}
            if attempt == 0:
                kwargs["response_format"] = {"type": "json_object"}
            try:
                resp = self._chat(agent, settings, **kwargs)
            except LLMError as e:
                if attempt == 0 and "response_format" in str(e).lower():
                    continue  # this model does not support JSON mode; retry without it
                raise
            text = resp.choices[0].message.content or ""
            try:
                data = _extract_json(text)
                if isinstance(data, dict):
                    return data
                last_error = "the reply was not a JSON object"
            except (ValueError, json.JSONDecodeError) as e:
                last_error = str(e)
            messages = messages + [{"role": "assistant", "content": text},
                                   {"role": "user", "content": f"That was not valid JSON ({last_error}). "
                                                                "Reply with the JSON object only."}]
        raise LLMError(f"{agent}: the free model did not return valid JSON ({last_error}).")

    def chat(self, agent: str, settings: config.AgentSettings, messages: list[dict[str, Any]],
             tools: list[dict[str, Any]] | None = None):
        kwargs: dict[str, Any] = {"messages": messages}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        return self._chat(agent, settings, **kwargs).choices[0].message
