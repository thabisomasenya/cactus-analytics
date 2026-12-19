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

AGENT = "Analyst"

INSTRUCTIONS = """You are the Analyst in a team of data agents working for a business user.
The data has already been profiled and cleaned by other agents; their notes are on the whiteboard below.

How to answer:
- Answer only from the data. Use the run_sql tool on the table `clean` (DuckDB SQL) to get every number you state. Never guess a figure.
- Keep queries aggregated; you get at most a limited number of rows back.
- If a chart would make the answer clearer, call show_chart once with a query that returns the plotted columns.
- When the answer depends on how the data was cleaned (for example rows dropped or values filled), say so and cite the whiteboard step like [#4].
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
            answer = offline_answer(self.ws, question)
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
        sql = args.get("sql", "")
        try:
            if block.name == "run_sql":
                df = self.ws.query(sql, limit=config.MAX_SQL_ROWS)
                rows = records(df)
                answer.queries.append({"sql": sql, "purpose": args.get("purpose", ""), "rows": rows})
                self.board.write(AGENT, "Ran a query", args.get("purpose", "To answer the question."),
                                 code=sql, detail=f"{len(rows)} rows returned.")
                return {"type": "tool_result", "tool_use_id": block.id,
                        "content": json.dumps({"rows": rows, "row_count": len(rows),
                                               "truncated": len(rows) >= config.MAX_SQL_ROWS}, default=str)}
            if block.name == "show_chart":
                df = self.ws.query(sql, limit=2000)
                spec = {"title": args["title"], "chart": args["chart"], "x": args["x"],
                        "y": None if args["chart"] != "scatter" else args["y"],
                        "agg": "sum", "color": None, "time_grain": None, "top_n": None, "why": ""}
                if args["chart"] != "scatter" and args["y"] != "value" and args["y"] in df.columns:
                    df = df.rename(columns={args["y"]: "value"})
                    spec["y"] = args["y"]
                fig = visualiser.build_figure(spec, df)
                answer.charts.append({"spec": spec, "sql": sql, "figure": fig})
                self.board.write(AGENT, f"Drew a chart: {args['title']}", "A picture makes this answer clearer.",
                                 code=sql)
                return {"type": "tool_result", "tool_use_id": block.id,
                        "content": f"Chart shown to the user ({len(df)} points)."}
            raise ValueError(f"unknown tool {block.name}")
        except (SQLError, ValueError, KeyError) as e:
            self.board.write(AGENT, "A query failed", "I will correct it and try again.", code=sql,
                             detail=str(e), kind="warning")
            return {"type": "tool_result", "tool_use_id": block.id, "content": f"Error: {e}", "is_error": True}


# ---------------- offline mode ----------------

_AGG_WORDS = {"total": "SUM", "sum": "SUM", "average": "AVG", "mean": "AVG", "avg": "AVG",
              "max": "MAX", "highest": "MAX", "min": "MIN", "lowest": "MIN"}


def offline_answer(ws: Workspace, question: str) -> Answer:
    """Without an API key the analyst understands two things: raw SQL, and
    'total|average|max|min <column> by <column>' / 'how many rows'."""
    q = question.strip()
    cols = [c["column"] for c in ws.schema("clean")]

    def find(word: str) -> str | None:
        word = word.strip(" ?.").lower()
        for c in cols:
            if c.lower() == word:
                return c
        for c in cols:
            if word and (word in c.lower() or c.lower() in word):
                return c
        return None

    sql = None
    if re.match(r"^\s*(select|with)\b", q, re.I):
        sql = q
    elif re.search(r"how many (rows|records)", q, re.I):
        sql = "SELECT COUNT(*) AS rows FROM clean"
    else:
        m = re.search(r"(total|sum|average|mean|avg|max|highest|min|lowest)\s+(?:of\s+)?([\w ]+?)\s+(?:by|per)\s+([\w ]+)",
                      q, re.I)
        if m:
            agg, ycol, xcol = _AGG_WORDS[m.group(1).lower()], find(m.group(2)), find(m.group(3))
            if ycol and xcol:
                sql = (f'SELECT "{xcol}", ROUND({agg}("{ycol}"), 2) AS value FROM clean '
                       f'GROUP BY 1 ORDER BY value DESC')
    if sql is None:
        return Answer(text="Offline mode understands SQL or questions like 'total Amount by Region'. "
                           "Add an ANTHROPIC_API_KEY to ask anything in plain language.")
    try:
        df = ws.query(sql, limit=config.MAX_SQL_ROWS)
    except SQLError as e:
        return Answer(text=f"That query failed: {e}")
    rows = records(df)
    text = "Here is what the data shows:\n\n" + df.head(15).to_markdown(index=False, floatfmt=",.2f") if len(df) else "No rows matched."
    return Answer(text=text, queries=[{"sql": sql, "purpose": "offline query", "rows": rows}])


__all__ = ["Analyst", "Answer", "LLMError"]
