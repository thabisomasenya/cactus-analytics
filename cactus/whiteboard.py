"""The whiteboard: a shared, append-only log where every agent writes what it did and why.

It is shown live in the UI, doubles as an audit trail, and the analyst cites its
entries when answering questions.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable


@dataclass
class Entry:
    id: int
    agent: str
    action: str
    why: str
    detail: str = ""
    code: str = ""
    result: Any = None
    kind: str = "step"  # step | finding | warning | question | answer
    at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))


class Whiteboard:
    def __init__(self, on_write: Callable[[Entry], None] | None = None):
        self.entries: list[Entry] = []
        self.on_write = on_write

    def write(
        self,
        agent: str,
        action: str,
        why: str,
        *,
        detail: str = "",
        code: str = "",
        result: Any = None,
        kind: str = "step",
    ) -> Entry:
        entry = Entry(len(self.entries) + 1, agent, action, why, detail, code, result, kind)
        self.entries.append(entry)
        if self.on_write:
            self.on_write(entry)
        return entry

    def by_agent(self, agent: str) -> list[Entry]:
        return [e for e in self.entries if e.agent == agent]

    def summary(self, max_chars: int = 6000) -> str:
        """A compact text version for the analyst to read and cite."""
        lines = []
        for e in self.entries:
            if e.kind in ("question", "answer"):
                continue
            line = f"[#{e.id}] {e.agent} - {e.action}. Why: {e.why}"
            if e.detail:
                line += f" ({e.detail})"
            lines.append(line)
        text = "\n".join(lines)
        return text if len(text) <= max_chars else text[: max_chars - 20] + "\n...(truncated)"

    def to_json(self) -> str:
        return json.dumps([asdict(e) for e in self.entries], indent=2, default=str)

    def to_markdown(self) -> str:
        out = ["# Whiteboard", ""]
        for e in self.entries:
            out.append(f"## #{e.id} · {e.agent} · {e.action}")
            out.append(f"**Why:** {e.why}")
            if e.detail:
                out.append("")
                out.append(e.detail)
            if e.code:
                out += ["", "```", e.code, "```"]
            out.append("")
        return "\n".join(out)
