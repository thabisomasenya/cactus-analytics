"""Settings for the agents. Every value can be overridden with an environment variable.

Costs are controlled here: each agent has its own model and effort level, so you can
put the routine agents (profiler, cleaner, visualiser) on a cheaper model without
touching the analyst that answers questions.
"""

from __future__ import annotations

import os
from pathlib import Path
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODEL = "claude-opus-5-5"

# USD per 1M tokens (input, output). Used only for the cost estimate shown in the UI.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}
# Cache reads are billed at a fraction of the input price.
CACHE_READ_PRICES = {
    "claude-opus-5-5": 0.20,
    "claude-sonnet-5-5": 0.10,
    "claude-haiku-5-5": 0.01,
}

# Models that accept the server-side refusal fallback (Haiku has none).
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}


@dataclass(frozen=True)
class AgentSettings:
    model: str
    effort: str
    max_tokens: int


def _agent(name: str, model: str, effort: str, max_tokens: int) -> AgentSettings:
    key = name.upper()
    return AgentSettings(
        model=os.getenv(f"CACTUS_MODEL_{key}", os.getenv("CACTUS_MODEL", model)),
        effort=os.getenv(f"CACTUS_EFFORT_{key}", effort),
        max_tokens=int(os.getenv(f"CACTUS_MAX_TOKENS_{key}", max_tokens)),
    )


# Accuracy where it counts, cheaper models where it doesn't:
# - Analyst: Opus 5.5. Its answers are what the client sees, so it gets the strongest model.
# - Profiler and Cleaner: Sonnet 5.5, half Opus's price. A wrong cleaning step makes every later
#   answer wrong, so these are not put on the smallest model.
# - Visualiser: Haiku 5.5. Picking charts is low risk and Haiku is about 20x cheaper than Sonnet.
PROFILER = _agent("profiler", "claude-sonnet-5-5", "low", 8000)
CLEANER = _agent("cleaner", "claude-sonnet-5-5", "low", 8000)
VISUALISER = _agent("visualiser", "claude-haiku-5-5", "low", 8000)
ANALYST = _agent("analyst", DEFAULT_MODEL, "medium", 16000)

# How many sample rows each agent may see. Set to 0 to send only the schema and stats.
SAMPLE_ROWS = int(os.getenv("CACTUS_SAMPLE_ROWS", "8"))
# Hard cap on tool calls per question, so one question cannot run up the bill.
MAX_ANALYST_STEPS = int(os.getenv("CACTUS_MAX_ANALYST_STEPS", "6"))
# Rows returned to the model from one SQL query.
MAX_SQL_ROWS = int(os.getenv("CACTUS_MAX_SQL_ROWS", "50"))
# Turn the server-side refusal fallback off if your platform does not support it.
USE_FALLBACKS = os.getenv("CACTUS_USE_FALLBACKS", "1") == "1"


# Key prefixes, so a key pasted on the wrong line of .env still goes to the right provider.
FREE_KEY_PREFIXES = {"gsk_": "GROQ_API_KEY", "AIza": "GEMINI_API_KEY", "sk-or-": "OPENROUTER_API_KEY"}


def _move_misplaced_keys() -> None:
    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    for prefix, env in FREE_KEY_PREFIXES.items():
        if key.startswith(prefix):
            if not os.environ.get(env):
                os.environ[env] = key
            del os.environ["ANTHROPIC_API_KEY"]
            return


_move_misplaced_keys()


def claude_key_set() -> bool:
    """Claude credentials given explicitly in the environment or .env."""
    return bool(os.getenv("ANTHROPIC_API_KEY", "").strip() or os.getenv("ANTHROPIC_AUTH_TOKEN")
                or os.getenv("ANTHROPIC_PROFILE"))


def claude_signed_in() -> bool:
    """A browser sign-in from `ant auth login` is stored here and picked up by the SDK."""
    return (Path.home() / ".config" / "anthropic").is_dir()


def llm_enabled() -> bool:
    """True when the Claude agents should run. Order: CACTUS_PROVIDER, a Claude key, a free key, a CLI sign-in."""
    provider = os.getenv("CACTUS_PROVIDER", "auto").lower()
    if os.getenv("CACTUS_OFFLINE") == "1" or provider == "offline":
        return False
    if provider == "claude":
        return True
    if provider != "auto":
        return False  # a free provider was chosen by name
    if claude_key_set():
        return True
    if any(os.getenv(k) for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "CACTUS_FREE_API_KEY")):
        return False
    return claude_signed_in()
