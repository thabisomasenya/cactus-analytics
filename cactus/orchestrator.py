"""Orchestrator: runs the agents in order and hands each one what the last one found.

The order is fixed in code rather than chosen by a model. A planner model would add a
call (and cost) to every run without changing the order, which for this job is always
profile -> clean -> visualise -> answer questions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from . import config, free_llm
from .agents import cleaner, profiler, visualiser
from .agents.analyst import Analyst
from .engine import Workspace
from .llm import LLM, UsageMeter
from .whiteboard import Entry, Whiteboard

AGENT = "Orchestrator"


@dataclass
class Session:
    workspace: Workspace
    board: Whiteboard
    llm: Any
    profile: dict[str, Any] = field(default_factory=dict)
    cleaning: dict[str, Any] = field(default_factory=dict)
    charts: list[dict[str, Any]] = field(default_factory=list)
    analyst: Analyst | None = None

    @property
    def meter(self) -> UsageMeter | None:
        return self.llm.meter if self.llm else None

    @property
    def offline(self) -> bool:
        return self.llm is None


def pick_llm():
    """Claude if it is set up; otherwise a free cloud model if a free key is set; otherwise offline (None)."""
    if config.llm_enabled():
        return LLM()
    free = free_llm.detect()
    if free:
        return free_llm.FreeLLM(free)
    return None


def start(ws: Workspace, on_write: Callable[[Entry], None] | None = None, llm: Any = None,
          offline: bool | None = None) -> Session:
    if offline:
        return Session(ws, Whiteboard(on_write), None)
    return Session(ws, Whiteboard(on_write), llm if llm is not None else pick_llm())


def run_pipeline(s: Session, on_stage: Callable[[str], None] | None = None) -> Session:
    stage = on_stage or (lambda _: None)
    if s.offline:
        mode = "offline mode (no API key, rule-based agents)"
    elif getattr(s.llm, "kind", "") == "openai":
        mode = f"a free cloud model: {s.llm.label}"
    else:
        mode = "Claude-powered agents"
    s.board.write(AGENT, f"Started work on '{s.workspace.name}'",
                  "Each agent builds on the last: understand the data, clean it, chart it, then answer questions.",
                  detail=f"Running with {mode}.")

    stage("Profiler is reading the data")
    s.profile = profiler.run(s.workspace, s.board, s.llm)

    stage("Cleaner is fixing the data")
    s.cleaning = cleaner.run(s.workspace, s.board, s.llm, s.profile)
    s.profile["audit"] = s.cleaning.get("audit", {})

    stage("Visualiser is choosing charts")
    s.charts = visualiser.run(s.workspace, s.board, s.llm, s.profile)

    s.analyst = Analyst(s.workspace, s.board, s.llm, s.profile)
    s.board.write(AGENT, "Ready for questions",
                  "The data is profiled, cleaned and charted; the Analyst can now answer questions about it.",
                  detail="Try: " + " | ".join(s.profile.get("suggested_questions", [])[:3]))
    return s
