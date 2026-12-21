"""Visualiser agent: picks the charts that tell this dataset's story.

The model returns chart specs (type, columns, aggregation); code turns each spec into
SQL and a Plotly figure. The model never sees the full data.
"""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import plotly.graph_objects as go

from .. import config
from ..engine import SQLError, Workspace
from ..llm import LLM
from ..repair import repair
from .profiler import rank_measures
from ..whiteboard import Whiteboard

AGENT = "Visualiser"

CHARTS = ["bar", "line", "scatter", "histogram", "box"]
AGGS = ["sum", "mean", "count", "median", "max", "min"]
GRAINS = ["day", "week", "month", "quarter", "year"]

_ns = {"anyOf": [{"type": "string"}, {"type": "null"}]}

SCHEMA = {
    "type": "object",
    "properties": {
        "charts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "chart": {"type": "string", "enum": CHARTS},
                    "x": {"type": "string"},
                    "y": _ns,
                    "agg": {"anyOf": [{"type": "string", "enum": AGGS}, {"type": "null"}]},
                    "color": _ns,
                    "time_grain": {"anyOf": [{"type": "string", "enum": GRAINS}, {"type": "null"}]},
                    "top_n": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                    "why": {"type": "string"},
                },
                "required": ["title", "chart", "x", "y", "agg", "color", "time_grain", "top_n", "why"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["charts"],
    "additionalProperties": False,
}

SYSTEM = (
    "You are the Visualiser in a team of data agents. Pick 3 to 5 charts that would help a business "
    "owner understand this cleaned dataset quickly. Use only the column names given. Use 'line' with a "
    "time_grain for trends over a date column, 'bar' with an aggregation for comparing groups (set top_n "
    "for columns with many values), 'histogram' for the spread of one number, 'scatter' for the "
    "relation of two numbers, 'box' for spread by group. Only set color for a category with at most 3 "
    "values worth comparing; never put two measures on one chart. Never chart columns ending in _recorded, or the is_outlier and quality_flags columns: they are audit columns. For count, y may be null. For each "
    "chart say in one sentence what question it answers."
)

# Blue for emphasis, greys for everything else, a soft blue fill under trend lines. Up to three series get
# clearly separated lightness steps; more fall back to a validated colour palette.
TEXT = "#15161a"
INK, MID, LIGHT = "#3b4ff0", "#8e9bff", "#d8dae3"  # blue for emphasis, soft blue, grey
SERIES = [INK, MID, LIGHT]
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
FONT = 'Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'


def run(ws: Workspace, board: Whiteboard, llm: LLM | None, profile: dict[str, Any]) -> list[dict[str, Any]]:
    schema = ws.schema("clean")
    roles = {c["column"]: c["role"] for c in profile["columns"]}
    if llm is not None:
        prompt = json.dumps({
            "dataset_type": profile["dataset_type"],
            "columns": [{**c, "role": roles.get(c["column"], "other")} for c in schema],
            "column_stats": ws.column_stats("clean"),
        }, default=str)
        specs = repair(llm.json(AGENT, config.VISUALISER, SYSTEM, prompt, SCHEMA), SCHEMA)["charts"] or []
        specs = [{**sp, "title": sp.get("title") or f"{sp['chart']} of {sp['x']}", "why": sp.get("why") or ""}
                 for sp in specs if sp.get("chart") and sp.get("x")]
    else:
        specs = heuristic_specs(schema, roles, ws)

    audit_cols = {c["column"] for c in schema if c["column"].endswith("_recorded") or c["column"] in ("is_outlier", "quality_flags")}
    specs = [sp for sp in specs if not ({sp.get("x"), sp.get("y"), sp.get("color")} & audit_cols)]
    charts = []
    for spec in specs[:6]:
        try:
            sql = spec_to_sql(spec, {c["column"] for c in schema})
            data = ws.query(sql, limit=5000)
            fig = build_figure(spec, data)
        except (SQLError, ValueError, KeyError) as e:
            board.write(AGENT, f"Dropped chart '{spec['title']}'", f"It could not be built: {e}", kind="warning")
            continue
        charts.append({"spec": spec, "sql": sql, "figure": fig, "rows": len(data)})
        board.write(AGENT, f"Chart: {spec['title']}", spec["why"],
                    detail=f"{spec['chart']} chart from {len(data)} aggregated rows.", code=sql)
    return charts


def _q(col: str) -> str:
    return '"' + col.replace('"', '""') + '"'


def spec_to_sql(spec: dict[str, Any], columns: set[str]) -> str:
    x, y, color = spec["x"], spec.get("y"), spec.get("color")
    for c in (x, y, color):
        if c is not None and c not in columns:
            raise ValueError(f"column '{c}' does not exist")
    chart = spec["chart"]
    if chart in ("histogram", "scatter", "box"):
        cols = [c for c in (x, y, color) if c]
        cols = list(dict.fromkeys(cols))
        where = " AND ".join(f"{_q(c)} IS NOT NULL" for c in cols)
        return f"SELECT {', '.join(_q(c) for c in cols)} FROM clean WHERE {where}"

    agg = spec.get("agg") or ("count" if not y else "sum")
    measure = "COUNT(*)" if agg == "count" or not y else f"{agg.upper()}({_q(y)})"
    if agg == "median" and y:
        measure = f"MEDIAN({_q(y)})"
    xexpr = _q(x)
    if spec.get("time_grain"):
        xexpr = f"DATE_TRUNC('{spec['time_grain']}', CAST({_q(x)} AS TIMESTAMP))"
    group = [f"{xexpr} AS {_q(x)}"] + ([_q(color)] if color else [])
    group_by = ", ".join(str(i + 1) for i in range(len(group)))
    order = f"{_q(x)}" if chart == "line" else "value DESC"
    sql = (f"SELECT {', '.join(group)}, {measure} AS value FROM clean "
           f"WHERE {_q(x)} IS NOT NULL GROUP BY {group_by} ORDER BY {order}")
    if spec.get("top_n") and chart == "bar" and not color:
        sql += f" LIMIT {int(spec['top_n'])}"
    return sql


def _layout(fig: go.Figure, title: str, xlab: str, ylab: str) -> go.Figure:
    fig.update_layout(
        title={"text": f"<b>{title}</b>", "font": {"size": 16, "color": TEXT}, "x": 0.02, "y": 0.95},
        font={"family": FONT, "color": TEXT, "size": 13},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin={"l": 10, "r": 10, "t": 56, "b": 10},
        height=340,
        hovermode="closest",
        hoverlabel={"bgcolor": TEXT, "font": {"color": "#ffffff", "family": FONT}, "bordercolor": TEXT},
        legend={"orientation": "h", "y": -0.18, "font": {"color": "#3a3a3c"}},
        bargap=0.3,
    )
    fig.update_xaxes(title={"text": xlab, "font": {"color": MID, "size": 12}}, showgrid=False, showline=False,
                     ticks="", tickfont={"color": MID}, automargin=True)
    fig.update_yaxes(title={"text": ylab, "font": {"color": MID, "size": 12}}, showgrid=True, gridcolor="#eee8de",
                     zeroline=False, showline=False, ticks="", tickfont={"color": MID}, automargin=True)
    return fig


def build_figure(spec: dict[str, Any], data: pd.DataFrame) -> go.Figure:
    if data.empty:
        raise ValueError("no data for this chart")
    chart, x, y, color = spec["chart"], spec["x"], spec.get("y"), spec.get("color")
    fig = go.Figure()
    agg = spec.get("agg") or ("count" if not y else "sum")
    ylab = "count" if agg == "count" or not y else f"{agg} of {y}"

    groups = [(None, data)] if not color else list(data.groupby(color, sort=True))[:8]
    colors = SERIES if len(groups) <= 3 else PALETTE
    for i, (name, part) in enumerate(groups):
        c = colors[i % len(colors)]
        label = str(name) if name is not None else (ylab if chart in ("bar", "line") else (y or x))
        if chart == "bar":
            xs = part[x].astype(str) if not spec.get("time_grain") else part[x]
            if color is None:
                # Grey bars with the leader in dark ink, labelled with its value.
                lead = part["value"].idxmax() if len(part) else None
                fills = [INK if idx == lead else LIGHT for idx in part.index]
            else:
                fills = c
            fig.add_bar(x=xs, y=part["value"], name=label, marker={"color": fills, "cornerradius": 8},
                        text=part["value"], texttemplate="%{text:.3s}", textposition="outside",
                        textfont={"color": "#3a3a3c", "size": 12}, cliponaxis=False)
        elif chart == "line":
            fill = "tozeroy" if color is None else None
            fig.add_scatter(x=part[x], y=part["value"], mode="lines+markers", name=label, fill=fill,
                            fillcolor="rgba(59,79,240,0.10)", line={"color": c, "width": 2.5, "shape": "spline",
                                                                       "smoothing": 0.6},
                            marker={"size": 8, "color": c, "line": {"color": "#ffffff", "width": 2}})
        elif chart == "histogram":
            fig.add_histogram(x=part[x], name=label, marker={"color": MID if color is None else c,
                                                             "line": {"color": "#ffffff", "width": 2},
                                                             "cornerradius": 6})
            ylab = "count"
        elif chart == "scatter":
            fig.add_scatter(x=part[x], y=part[y], mode="markers", name=label,
                            marker={"color": c, "size": 9, "opacity": 0.75, "line": {"color": "#ffffff", "width": 1.5}})
            ylab = y
        elif chart == "box":
            fig.add_box(x=part[x] if y else None, y=part[y] if y else part[x], name=label,
                        marker={"color": c}, line={"color": c}, fillcolor="rgba(59,79,240,0.12)")
            ylab = y or x
    fig.update_layout(showlegend=bool(color))
    return _layout(fig, spec["title"], x, ylab)


# ---------------- offline heuristics ----------------

def heuristic_specs(schema: list[dict[str, str]], roles: dict[str, str], ws: Workspace) -> list[dict[str, Any]]:
    types = {c["column"]: c["type"] for c in schema}
    measures = [c for c in types if roles.get(c) in ("currency", "measure") and _numeric(types[c])]
    measures = rank_measures(measures, roles)  # revenue before unit price
    dates = [c for c in types if "DATE" in types[c] or "TIMESTAMP" in types[c]]
    cats = [c for c in types if roles.get(c) in ("category", "location") and c not in dates]
    base = {"y": None, "agg": None, "color": None, "time_grain": None, "top_n": None}
    specs = []
    m = measures[0] if measures else None
    if dates:
        specs.append({**base, "title": f"{m or 'Rows'} per month", "chart": "line", "x": dates[0], "y": m,
                      "agg": "sum" if m else "count", "time_grain": "month",
                      "why": "Shows whether the business is growing or shrinking over time."})
    for cat in cats[:2]:
        specs.append({**base, "title": f"{m or 'Rows'} by {cat}", "chart": "bar", "x": cat, "y": m,
                      "agg": "sum" if m else "count", "top_n": 10,
                      "why": f"Shows which {cat} contributes the most."})
    if m:
        specs.append({**base, "title": f"Spread of {m}", "chart": "histogram", "x": m,
                      "why": f"Shows the typical {m} and any unusual values."})
    if len(measures) >= 2:
        specs.append({**base, "title": f"{measures[1]} vs {measures[0]}", "chart": "scatter",
                      "x": measures[1], "y": measures[0],
                      "why": "Shows whether the two numbers move together."})
    return specs


def _numeric(t: str) -> bool:
    return any(k in t for k in ("INT", "DOUBLE", "FLOAT", "DECIMAL", "REAL", "NUMERIC"))
