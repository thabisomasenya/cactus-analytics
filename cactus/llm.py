"""Thin wrapper around the Claude API: JSON calls, tool calls and a running cost meter."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import anthropic

from . import config

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(RuntimeError):
    pass


@dataclass
class UsageMeter:
    """Adds up tokens and estimated cost across every call in a session."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cost_usd: float = 0.0
    by_agent: dict[str, float] = field(default_factory=dict)

    def add(self, agent: str, model: str, usage: Any) -> None:
        inp = getattr(usage, "input_tokens", 0) or 0
        out = getattr(usage, "output_tokens", 0) or 0
        cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
        cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
        in_price, out_price = config.PRICES.get(model, config.PRICES[config.DEFAULT_MODEL])
        read_price = config.CACHE_READ_PRICES.get(model, in_price * 0.1)
        cost = (
            inp * in_price + cache_write * in_price * 1.25 + cache_read * read_price + out * out_price
        ) / 1_000_000
        self.calls += 1
        self.input_tokens += inp + cache_write
        self.output_tokens += out
        self.cache_read_tokens += cache_read
        self.cost_usd += cost
        self.by_agent[agent] = self.by_agent.get(agent, 0.0) + cost

    def add_free(self, agent: str, input_tokens: int, output_tokens: int) -> None:
        """A call to a free provider: count the tokens, cost nothing."""
        self.calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.by_agent.setdefault(agent, 0.0)


class LLM:
    kind = "anthropic"
    label = "Claude"

    def __init__(self, meter: UsageMeter | None = None, client: anthropic.Anthropic | None = None):
        self.client = client or anthropic.Anthropic()
        self.meter = meter or UsageMeter()

    def _create(self, agent: str, settings: config.AgentSettings, **kwargs: Any):
        params: dict[str, Any] = {
            "model": settings.model,
            "max_tokens": settings.max_tokens,
            "output_config": {**kwargs.pop("output_config", {}), "effort": settings.effort},
            **kwargs,
        }
        if config.USE_FALLBACKS and settings.model in config.FALLBACK_MODELS:
            params["betas"] = [FALLBACK_BETA]
            params["fallbacks"] = "default"
        try:
            response = self.client.beta.messages.create(**params)
        except anthropic.AuthenticationError as e:
            raise LLMError("Claude rejected the API key. If you meant to use a free Groq key, put it on the "
                           "GROQ_API_KEY= line in .env and leave ANTHROPIC_API_KEY= empty, or set "
                           "CACTUS_PROVIDER=groq. Then restart the app.") from e
        except anthropic.RateLimitError as e:
            raise LLMError("Claude is rate limiting this key. Try again in a minute.") from e
        except anthropic.BadRequestError as e:
            raise LLMError(f"Claude rejected the request: {e.message}") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"Claude API error {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Could not reach the Claude API. Check the network.") from e
        self.meter.add(agent, response.model or settings.model, response.usage)
        if response.stop_reason == "refusal":
            raise LLMError("Claude declined this request.")
        return response

    def json(
        self,
        agent: str,
        settings: config.AgentSettings,
        system: str,
        prompt: str,
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        """One call that must return JSON matching `schema`."""
        response = self._create(
            agent,
            settings,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"format": {"type": "json_schema", "schema": schema}},
        )
        if response.stop_reason == "max_tokens":
            raise LLMError(f"{agent}: the reply was cut off. Raise CACTUS_MAX_TOKENS_{agent.upper()}.")
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError(f"{agent}: the reply was not valid JSON.") from e

    def tool_turn(
        self,
        agent: str,
        settings: config.AgentSettings,
        system: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ):
        """One step of a tool-use loop. The caller runs the tools and loops."""
        return self._create(
            agent,
            settings,
            system=system,
            messages=messages,
            tools=tools,
            cache_control={"type": "ephemeral"},
        )
