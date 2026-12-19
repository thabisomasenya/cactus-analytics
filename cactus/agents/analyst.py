"""Analyst agent: answers questions about the data by writing SQL against the cleaned table.

It reads the whiteboard so it knows how the data was prepared, cites the steps it
relied on, and logs every query it runs back to the whiteboard.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from .. import config
from ..engine import SQLError, Workspace, records
from ..llm import LLM, LLMError
from ..whiteboard import Whiteboard
from . import visualiser
from .offline_qa import OfflineQA

AGENT = "Analyst"

INSTRUCTIONS = """You are the Analyst in a team of data agents working for a business user.
The data has already been profiled and cleaned by other agents; their notes are on the whiteboard below.

How to answer:
- Answer only from the data. Use the run_sql tool on the table `clean` (DuckDB SQL) to get every number you state. Never guess a figure.
- Keep queries aggregated; you get at most a limited number of rows back.
- If a chart would make the answer clearer, call show_chart once with a query that returns the plotted columns.
- When the answer depends on how the data was cleaned (for example rows dropped or values filled), say so and cite the whiteboard step like [#4].
- Read the Auditor's notes on the whiteboard. If rows were excluded (invalid values, impossible dates), or if a ranking changes when flagged extreme rows are left out, say so in the answer and cite the step. Columns ending in _recorded hold original values before recalculation; use the recalculated column unless asked about the recorded figures.
- If the data cannot answer the question, say what is missing.
- Reply in plain language for a business owner: lead with the answer in one or two sentences, then a few supporting numbers. No SQL in the reply."""

TOOLS = [
    {
        "name": "run_sql",
        "description": "Run one read-only DuckDB SELECT query against the table `clean` and get the rows back as JSON.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "A single SELECT (or WITH ... SELECT) query."},
                "purpose": {"type": "string", "description": "One sentence: what this query checks and why."},
            },
            "required": ["sql", "purpose"],
            "additionalProperties": False,
        },
    },
    {
        "name": "show_chart",
        "description": "Show the user a chart. The query must return the x column, and a column named `value` "
                       "for bar/line charts (or the y column for scatter).",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string"},
                "chart": {"type": "string", "enum": ["bar", "line", "scatter"]},
                "x": {"type": "string"},
                "y": {"type": "string", "description": "Use `value` for bar/line."},
                "title": {"type": "string"},
            },
            "required": ["sql", "chart", "x", "y", "title"],
            "additionalProperties": False,
        },
    },
]


@dataclass
class Answer:
    text: str
    queries: list[dict[str, Any]] = field(default_factory=list)
    charts: list[dict[str, Any]] = field(default_factory=list)
    cited: list[int] = field(default_factory=list)


class Analyst:
    def __init__(self, ws: Workspace, board: Whiteboard, llm: LLM | None, profile: dict[str, Any]):
        self.ws, self.board, self.llm, self.profile = ws, board, llm, profile
        self.messages: list[dict[str, Any]] = []
        self._system: list[dict[str, Any]] | None = None
        self._offline: OfflineQA | None = None
        self._recent: list[tuple[str, str]] = []

    def system(self) -> list[dict[str, Any]]:
        # Built once per dataset and kept byte-identical so it is served from the prompt cache.
        if self._system is None:
            context = {
                "dataset_type": self.profile["dataset_type"],
                "description": self.profile["description"],
                "row_grain": self.profile["row_grain"],
                "table": "clean",
                "row_count": self.ws.row_count("clean"),
                "schema": self.ws.schema("clean"),
                "column_meanings": [{k: c[k] for k in ("column", "role", "meaning")} for c in self.profile["columns"]],
                "column_stats": self.ws.column_stats("clean"),
            }
            self._system = [
                {"type": "text", "text": INSTRUCTIONS},
                {"type": "text", "text": "Dataset:\n" + json.dumps(context, default=str)
                 + "\n\nWhiteboard (how the data was prepared):\n" + self.board.summary(),
                 "cache_control": {"type": "ephemeral"}},
            ]
        return self._system

    def ask(self, question: str) -> Answer:
        self.board.write(AGENT, "Received a question", "The user asked about the data.", detail=question,
                         kind="question")
        if self.llm is None:
            if self._offline is None:
                self._offline = OfflineQA(self.ws, self.profile)
            answer = offline_answer(self._offline, question)
            for q in answer.queries:
                self.board.write(AGENT, "Ran a query", "Offline mode turned the question into SQL.", code=q["sql"],
                                 detail=f"{len(q['rows'])} rows returned.")
        elif getattr(self.llm, "kind", "anthropic") == "openai":
            answer = self._ask_free(question)
        else:
            answer = self._ask_llm(question)
        answer.cited = sorted({int(n) for n in re.findall(r"\[#(\d+)\]", answer.text)})
        self.board.write(AGENT, "Answered", "Based on the queries above"
                         + (f" and whiteboard steps {', '.join('#' + str(c) for c in answer.cited)}" if answer.cited else "")
                         + ".", detail=answer.text, kind="answer")
        return answer

    def _ask_llm(self, question: str) -> Answer:
        answer = Answer(text="")
        self.messages.append({"role": "user", "content": question})
        for _ in range(config.MAX_ANALYST_STEPS):
            response = self.llm.tool_turn(AGENT, config.ANALYST, self.system(), self.messages, TOOLS)
            self.messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "pause_turn":
                continue
            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if not tool_uses:
                answer.text = "\n".join(b.text for b in response.content if b.type == "text").strip()
                return answer
            results = [self._run_tool(b, answer) for b in tool_uses]
            self.messages.append({"role": "user", "content": results})
        # Out of steps: ask for a final answer with what it already has, without more tool calls.
        self.messages.append({"role": "user", "content": "You have reached the query limit. Answer now with what you found."})
        response = self.llm.tool_turn(AGENT, config.ANALYST, self.system(), self.messages,
                                      TOOLS)
        self.messages.append({"role": "assistant", "content": response.content})
        answer.text = "\n".join(b.text for b in response.content if b.type == "text").strip() or \
            "I could not finish this answer within the query limit."
        tool_uses = [b for b in response.content if b.type == "tool_use"]
        if tool_uses:  # keep the history valid even though we stop here
            self.messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": b.id, "content": "Query limit reached.", "is_error": True}
                for b in tool_uses]})
        return answer

    def _run_tool(self, block: Any, answer: Answer) -> dict[str, Any]:
        args = block.input if isinstance(block.input, dict) else {}
        content, is_error = self._execute(block.name, args, answer)
        result = {"type": "tool_result", "tool_use_id": block.id, "content": content}
        if is_error:
            result["is_error"] = True
        return result

    def _execute(self, name: str, args: dict[str, Any], answer: Answer) -> tuple[str, bool]:
        """Run one tool call from any provider. Returns (content for the model, is_error)."""
        sql = str(args.get("sql") or "")
        try:
            if name == "run_sql":
                df = self.ws.query(sql, limit=config.MAX_SQL_ROWS)
                rows = records(df)
                purpose = str(args.get("purpose") or "To answer the question.")
                answer.queries.append({"sql": sql, "purpose": purpose, "rows": rows})
                self.board.write(AGENT, "Ran a query", purpose, code=sql, detail=f"{len(rows)} rows returned.")
                return json.dumps({"rows": rows, "row_count": len(rows),
                                   "truncated": len(rows) >= config.MAX_SQL_ROWS}, default=str), False
            if name == "show_chart":
                df = self.ws.query(sql, limit=2000)
                chart = args.get("chart") if args.get("chart") in ("bar", "line", "scatter") else "bar"
                title, x, y = str(args.get("title") or "Chart"), args.get("x"), args.get("y") or "value"
                if x not in df.columns:
                    raise ValueError(f"the query has no column '{x}'")
                spec = {"title": title, "chart": chart, "x": x, "y": y if chart == "scatter" else None,
                        "agg": "sum", "color": None, "time_grain": None, "top_n": None, "why": ""}
                if chart != "scatter" and y != "value" and y in df.columns:
                    df = df.rename(columns={y: "value"})
                    spec["y"] = y
                fig = visualiser.build_figure(spec, df)
                answer.charts.append({"spec": spec, "sql": sql, "figure": fig})
                self.board.write(AGENT, f"Drew a chart: {title}", "A picture makes this answer clearer.", code=sql)
                return f"Chart shown to the user ({len(df)} points).", False
            raise ValueError(f"unknown tool {name}")
        except (SQLError, ValueError, KeyError) as e:
            self.board.write(AGENT, "A query failed", "I will correct it and try again.", code=sql,
                             detail=str(e), kind="warning")
            return f"Error: {e}", True

    # ---------------- free OpenAI-compatible providers ----------------

    def _ask_free(self, question: str) -> Answer:
        answer = Answer(text="")
        # Free tiers have small per-minute token budgets, so each question starts from the dataset context
        # plus the last two questions and answers, not the full tool history.
        system_text = "\n\n".join(b["text"] for b in self.system())
        self.messages = [{"role": "system", "content": system_text}]
        for q, a in self._recent[-2:]:
            self.messages += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        self.messages.append({"role": "user", "content": question})
        answer = self._free_loop(answer)
        self._recent.append((question, answer.text))
        return answer

    def _free_loop(self, answer: Answer) -> Answer:
        tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                   "parameters": t["input_schema"]}} for t in TOOLS]
        for step in range(config.MAX_ANALYST_STEPS + 1):
            last = step == config.MAX_ANALYST_STEPS
            if last:
                self.messages.append({"role": "user", "content": "You have reached the query limit. "
                                                                 "Answer now with what you found."})
            msg = self.llm.chat(AGENT, config.ANALYST, self.messages, None if last else tools)
            calls = list(getattr(msg, "tool_calls", None) or [])
            entry: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
            if calls:
                entry["tool_calls"] = [{"id": c.id, "type": "function",
                                        "function": {"name": c.function.name, "arguments": c.function.arguments}}
                                       for c in calls]
            self.messages.append(entry)
            if not calls:
                answer.text = (msg.content or "").strip() or "The model returned an empty answer. Try rephrasing."
                return answer
            for c in calls:
                try:
                    args = json.loads(c.function.arguments or "{}")
                    if not isinstance(args, dict):
                        raise ValueError
                    content, _ = self._execute(c.function.name, args, answer)
                except (json.JSONDecodeError, ValueError):
                    content = "Error: the tool arguments were not valid JSON. Send an object with the listed fields."
                self.messages.append({"role": "tool", "tool_call_id": c.id, "content": content})
        answer.text = "I could not finish this answer within the query limit."
        return answer


# ---------------- offline mode ----------------

def offline_answer(qa: OfflineQA, question: str) -> Answer:
    """Without an API key, the rule-based reader in offline_qa.py answers common question types."""
    reply = qa.answer(question, max_rows=config.MAX_SQL_ROWS)
    ans = Answer(text=reply.text)
    if reply.sql:
        ans.queries.append({"sql": reply.sql, "purpose": "Offline question reader",
                            "rows": records(reply.df) if reply.df is not None else []})
    if reply.chart is not None and reply.df is not None:
        try:
            ans.charts.append({"spec": reply.chart, "sql": reply.sql,
                               "figure": visualiser.build_figure(reply.chart, reply.df)})
        except (ValueError, KeyError):
            pass
    return ans


__all__ = ["Analyst", "Answer", "LLMError"]
