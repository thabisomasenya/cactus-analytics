"""Offline question reader: turns common business questions into SQL without an LLM.

It understands, in any combination:
  - what to measure:  total / average / median / max / min / count / how many / unique
  - which column:     named columns, plus words like revenue, sales, money (the main money column)
                      and orders, rows, transactions (a count)
  - grouping:         by / per / for each / across / which <column>
  - ranking:          top 5, bottom 3, best, worst, highest, lowest
  - time:             per month, monthly, over time, trend, by year / quarter / week / day
  - growth:           growth, change, month on month (adds % change per period)
  - filters:          any category value in the question ("in Gauteng", "Online orders"), years ("in 2025")
  - comparisons:      "Gauteng vs Western Cape", "compare Online and Store"
  - shares:           share, percentage, % of
  - overviews:        summary / overview, missing values, columns
Anything else falls back to a help message. Raw SQL is always accepted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from ..engine import SQLError, Workspace
from .profiler import rank_measures

AGG_WORDS = [
    (r"\b(average|avg|mean|typical)\b", "AVG"),
    (r"\bmedian\b", "MEDIAN"),
    (r"\b(max|maximum|largest|biggest)\b", "MAX"),
    (r"\b(min|minimum|smallest)\b", "MIN"),
    (r"\b(unique|distinct|different)\b", "COUNT_DISTINCT"),
    (r"\b(how many|number of|count)\b", "COUNT"),
    (r"\b(total|sum|overall|altogether)\b", "SUM"),
]
MONEY_WORDS = r"\b(revenue|sales|sell|sells|selling|sold|perform\w*|income|turnover|money|spend|spent|earn\w*|value|rand)\b"
COUNT_WORDS = r"\b(orders|rows|records|transactions|entries|deals|purchases|customers)\b"
GRAINS = {"day": "day", "daily": "day", "week": "week", "weekly": "week", "month": "month",
          "monthly": "month", "quarter": "quarter", "quarterly": "quarter", "year": "year",
          "yearly": "year", "annual": "year", "annually": "year"}
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10}


@dataclass
class Plan:
    agg: str = "SUM"
    measure: str | None = None
    group: str | None = None
    grain: str | None = None
    date_col: str | None = None
    filters: list[tuple[str, list[str]]] = field(default_factory=list)
    year: int | None = None
    limit: int | None = None
    ascending: bool = False
    share: bool = False
    growth: bool = False
    headline_one: bool = False  # "which X ..." -> lead with the single winner


@dataclass
class Reply:
    text: str
    sql: str | None = None
    df: pd.DataFrame | None = None
    chart: dict[str, Any] | None = None


def _q(col: str) -> str:
    return '"' + col.replace('"', '""') + '"'


def _lit(v: str) -> str:
    return "'" + str(v).replace("'", "''") + "'"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


class OfflineQA:
    def __init__(self, ws: Workspace, profile: dict[str, Any]):
        self.ws = ws
        self.types = {c["column"]: c["type"] for c in ws.schema("clean")}
        roles = {c["column"]: c["role"] for c in profile.get("columns", [])}
        self.roles = {c: roles.get(c, "other") for c in self.types}
        num = lambda c: any(k in self.types[c] for k in ("INT", "DOUBLE", "FLOAT", "DECIMAL", "REAL", "NUMERIC"))
        self.numeric = [c for c in self.types if num(c) and self.roles[c] not in ("id",)]
        self.dates = [c for c in self.types if "DATE" in self.types[c] or "TIMESTAMP" in self.types[c]]
        measures = [c for c in self.numeric if self.roles[c] in ("currency", "measure", "percentage")]
        ranked = rank_measures(measures or self.numeric, self.roles)
        self.main_measure = ranked[0] if ranked else None
        self.categories = [c for c in self.types if c not in self.dates and c not in self.numeric
                           and self.roles[c] not in ("id", "text", "email", "phone")]
        self.values = self._category_values()
        self.audit = profile.get("audit") or {}

    def _category_values(self) -> list[tuple[str, str]]:
        """(column, value) pairs a question might mention, longest value first."""
        pairs = []
        for c in self.categories:
            try:
                vals = self.ws.query(f"SELECT DISTINCT CAST({_q(c)} AS VARCHAR) AS v FROM clean "
                                     f"WHERE {_q(c)} IS NOT NULL", limit=60)["v"].tolist()
            except SQLError:
                continue
            if len(vals) <= 50:
                pairs += [(c, v) for v in vals if v and _norm(v) and _norm(v) not in ("true", "false", "unknown")]
        return sorted(pairs, key=lambda p: -len(p[1]))

    # ---------------- matching ----------------

    def _find_column(self, phrase: str, pool: list[str] | None = None) -> str | None:
        words = _norm(phrase)
        if not words:
            return None
        pool = pool or list(self.types)
        if "recorded" not in words:  # audit copies of original values are only used when asked for
            pool = [c for c in pool if not c.endswith("_recorded")]
        for c in sorted(pool, key=lambda c: -len(c)):
            n = _norm(c)
            if n and (re.search(rf"\b{re.escape(n)}s?\b", words) or re.search(rf"\b{re.escape(n.rstrip('s'))}(s|es)?\b", words)):
                return c
        # single word of a multi-word column, e.g. "date" -> "Order Date"
        for c in sorted(pool, key=lambda c: -len(c)):
            for part in _norm(c).split():
                if len(part) > 3 and re.search(rf"\b{re.escape(part)}s?\b", words):
                    return c
        return None

    def plan(self, question: str) -> Plan | str:
        q = " " + question.lower().strip(" ?.!") + " "
        p = Plan()

        # --- aggregation ---
        for pattern, agg in AGG_WORDS:
            if re.search(pattern, q):
                p.agg = agg
                break
        else:
            p.agg = "SUM" if (re.search(MONEY_WORDS, q) or self._find_column(q, self.numeric)) else "COUNT"

        # --- time ---
        grain = next((GRAINS[w] for w in re.findall(r"\b(\w+)\b", q) if w in GRAINS), None)
        trend = re.search(r"\b(over time|trend|trends|growth|grow|growing|change|changed|changing|"
                          r"month on month|year on year|mom|yoy)\b", q)
        if (grain or trend) and self.dates:
            p.grain = grain or "month"
            p.date_col = self._find_column(q, self.dates) or self.dates[0]
            p.growth = bool(re.search(r"\b(growth|grow|growing|change|changed|on month|on year|mom|yoy)\b", q))
        m = re.search(r"\b(?:in|during|for)\s+(20\d\d|19\d\d)\b", q)
        if m and self.dates:
            p.year = int(m.group(1))
            p.date_col = p.date_col or self._find_column(q, self.dates) or self.dates[0]

        # --- filters: category values named in the question ---
        taken: list[str] = []
        scan = q
        for col, val in self.values:
            pattern = rf"(?<![a-z0-9]){re.escape(_norm(val))}(?![a-z0-9])"
            if re.search(pattern, _norm(scan)):
                existing = next((f for f in p.filters if f[0] == col), None)
                if existing:
                    existing[1].append(val)
                else:
                    p.filters.append((col, [val]))
                taken.append(val)
                scan = re.sub(re.escape(val.lower()), " ", scan)

        # --- grouping ---
        candidates = []
        m = re.search(r"\b(?:by|per|for each|for every|across|each|split by|broken down by)\s+([a-z0-9 _\-]+?)"
                      r"(?=\s+(?:in|for|during|with|where|and|over|vs|versus|top|bottom)\b|$|\s*$)", scan)
        if m:
            candidates.append((m.group(1), False))
        m = re.search(r"\b(?:top|bottom|best|worst|first|last)\s+(?:\d+\s+|(?:one|two|three|four|five|six|seven|eight|nine|ten)\s+)?"
                      r"(?:selling\s+|performing\s+)?([a-z0-9 _\-]+?)(?=\s+(?:by|for|in|with|has|had|is|was|are|were)\b|\s*$)", scan)
        if m:
            candidates.append((m.group(1), True))
        m = re.search(r"\b(?:which|what)\s+([a-z0-9 _\-]+?)\s+"
                      r"(?:has|had|have|is|was|are|were|sells|sold|made|makes|brings|brought|did|does|gets|got|by|with|in)\b", scan)
        if m:
            candidates.append((m.group(1), q.lstrip().startswith(("which", "what"))))
        for phrase, one in candidates:
            words = _norm(phrase)
            if words in GRAINS or words.rstrip("s") in GRAINS:
                if self.dates:
                    p.grain = GRAINS.get(words, GRAINS.get(words.rstrip("s")))
                    p.date_col = p.date_col or self.dates[0]
                    p.headline_one = one
                break
            col = self._find_column(phrase, self.categories)
            if col:
                p.group, p.headline_one = col, one
                break
        # A ranking word plus a category column named anywhere ("best selling product") groups by it.
        if not p.group and not p.grain and re.search(
                r"\b(most|least|best|worst|top|bottom|highest|lowest|biggest|smallest|fewest)\b", q):
            col = self._find_column(scan, self.categories)
            if col and not any(f[0] == col for f in p.filters):
                p.group, p.headline_one = col, True
        # Comparing named values of one column ("Gauteng vs Western Cape") groups by that column.
        if not p.group and not p.grain:
            multi = next((f for f in p.filters if len(f[1]) > 1), None)
            if multi:
                p.group = multi[0]

        # --- measure ---
        if p.agg not in ("COUNT",):
            named = self._find_column(scan, [c for c in self.numeric if c != p.group])
            if named:
                p.measure = named
            elif re.search(MONEY_WORDS, q) or p.agg in ("SUM", "AVG", "MEDIAN", "MAX", "MIN"):
                p.measure = self.main_measure
        if p.agg == "COUNT_DISTINCT":
            target = self._find_column(scan, [c for c in self.types if c != p.group])
            if not target:
                return "Which column should I count unique values of?"
            p.measure = target
        elif re.search(COUNT_WORDS, q) and p.agg == "SUM" and not self._find_column(scan, self.numeric):
            p.agg, p.measure = "COUNT", None
        if p.agg in ("SUM", "AVG", "MEDIAN", "MAX", "MIN") and not p.measure:
            p.agg = "COUNT"
        # "how many ... were sold" means units, when there is a quantity column.
        if p.agg == "COUNT" and re.search(r"\b(sold|sell|units|items)\b", q):
            qty = next((c for c in self.numeric if re.search(r"qty|quantity|units|items", c, re.I)), None)
            if qty:
                p.agg, p.measure = "SUM", qty

        # --- ranking ---
        m = re.search(r"\b(top|bottom|best|worst|highest|lowest|first|last)\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b", q)
        if m:
            n = m.group(2)
            p.limit = int(n) if n.isdigit() else NUMBER_WORDS[n]
            p.ascending = m.group(1) in ("bottom", "worst", "lowest", "last")
        elif re.search(r"\b(least|lowest|worst|bottom|smallest|fewest)\b", q) and p.group:
            p.ascending, p.headline_one = True, True
        elif re.search(r"\b(most|highest|best|top|largest|biggest)\b", q) and p.group:
            p.headline_one = True
        if p.grain and p.headline_one and re.search(r"\b(least|lowest|worst|smallest|fewest)\b", q):
            p.ascending = True
        if p.agg in ("MAX", "MIN") and p.group and not p.limit:
            p.headline_one = True

        p.share = bool(re.search(r"\b(share|percent|percentage|proportion|split|breakdown|contribution)\b|%", q))
        return p

    # ---------------- SQL ----------------

    def to_sql(self, p: Plan) -> str:
        if p.agg == "COUNT":
            measure_sql, label = "COUNT(*)", "number of rows"
        elif p.agg == "COUNT_DISTINCT":
            measure_sql, label = f"COUNT(DISTINCT {_q(p.measure)})", f"number of unique {p.measure} values"
        else:
            measure_sql = f"{p.agg}({_q(p.measure)})"
            label = {"SUM": "total", "AVG": "average", "MEDIAN": "median", "MAX": "max", "MIN": "min"}[p.agg] + f" {p.measure}"

        where = []
        for col, vals in p.filters:
            if col == p.group and len(vals) == 1:
                continue  # "which province ..." with one named value is still a filter below
            where.append(f"CAST({_q(col)} AS VARCHAR) IN ({', '.join(_lit(v) for v in vals)})")
        if p.year and p.date_col:
            where.append(f"YEAR({_q(p.date_col)}) = {p.year}")
        where_sql = f" WHERE {' AND '.join(where)}" if where else ""

        dims, order = [], "value DESC"
        if p.grain and p.date_col:
            dims.append(f"DATE_TRUNC('{p.grain}', CAST({_q(p.date_col)} AS TIMESTAMP)) AS period")
            order = "period"
        if p.group:
            dims.append(_q(p.group))
            if not p.grain:
                order = "value ASC" if p.ascending else "value DESC"
        p._label = label  # type: ignore[attr-defined]
        if not dims:
            counted = f"COUNT({_q(p.measure)})" if p.measure and p.agg != "COUNT_DISTINCT" else "COUNT(*)"
            return f"SELECT ROUND({measure_sql}, 2) AS value, {counted} AS rows_used FROM clean{where_sql}"

        group_by = ", ".join(str(i + 1) for i in range(len(dims)))
        null_guard = []
        if p.group:
            null_guard.append(f"{_q(p.group)} IS NOT NULL")
        if p.grain:
            null_guard.append(f"{_q(p.date_col)} IS NOT NULL")
        where_all = where + null_guard
        where_sql = f" WHERE {' AND '.join(where_all)}" if where_all else ""
        base = f"SELECT {', '.join(dims)}, ROUND({measure_sql}, 2) AS value FROM clean{where_sql} GROUP BY {group_by}"

        extras = []
        if p.share and not p.grain:
            extras.append("ROUND(100.0 * value / SUM(value) OVER (), 1) AS share_pct")
        if p.growth and p.grain and not p.group:
            extras.append("ROUND(100.0 * (value - LAG(value) OVER (ORDER BY period)) / "
                          "NULLIF(LAG(value) OVER (ORDER BY period), 0), 1) AS change_pct")
        sql = f"SELECT *{', ' + ', '.join(extras) if extras else ''} FROM ({base}) t ORDER BY {order}"
        if p.limit and not p.grain:
            sql += f" LIMIT {p.limit}"
        p._label = label  # type: ignore[attr-defined]
        return sql

    # ---------------- answering ----------------

    def answer(self, question: str, max_rows: int = 50) -> Reply:
        q = question.strip()
        if re.match(r"^\s*(select|with)\b", q, re.I):
            return self._run(q, "Here is the result of your query.", None, max_rows)
        low = q.lower()
        if re.search(r"\b(missing|blank|empty|null)\b", low):
            return self._missing()
        if re.search(r"\b(summary|summarise|summarize|overview|describe|tell me about)\b", low) and \
                not re.search(r"\b(by|per|which)\b", low):
            return self._overview()
        if re.search(r"\b(what )?columns\b|\bfields\b", low) and len(low.split()) <= 6:
            cols = ", ".join(f"{c} ({self.roles[c]})" for c in self.types)
            return Reply(text=f"The cleaned table has {len(self.types)} columns: {cols}.")

        p = self.plan(q)
        if isinstance(p, str):
            return Reply(text=p)
        if not any([p.group, p.grain, p.filters, p.year, p.measure]) and p.agg == "COUNT" and \
                not re.search(r"\b(how many|count|number of|total)\b", low):
            return Reply(text=HELP)
        sql = self.to_sql(p)
        reply = self._run(sql, "", p, max_rows)
        if reply.df is not None and not reply.df.empty:
            reply.text = self._explain(p, reply.df)
            reply.chart = self._chart(p, reply.df)
        return reply

    def _run(self, sql: str, text: str, p: Plan | None, max_rows: int) -> Reply:
        try:
            df = self.ws.query(sql, limit=max_rows)
        except SQLError as e:
            return Reply(text=f"That query failed: {e}", sql=sql)
        if df.empty:
            return Reply(text="No rows matched that question.", sql=sql, df=df)
        if not text:
            return Reply(text="", sql=sql, df=df)
        return Reply(text=text + "\n\n" + _table(df), sql=sql, df=df)

    def _explain(self, p: Plan, df: pd.DataFrame) -> str:
        label = getattr(p, "_label", "value")
        parts = [label]
        if p.group:
            parts.append(f"by {p.group}")
        if p.grain:
            parts.append(f"per {p.grain} of {p.date_col}")
        if p.filters:
            parts.append("for " + " and ".join(f"{c} = {' or '.join(v)}" for c, v in p.filters))
        if p.year:
            parts.append(f"in {p.year}")
        if p.limit:
            parts.append(f"({'bottom' if p.ascending else 'top'} {p.limit})")
        reading = "I read this as: " + " ".join(parts) + "."

        headline = ""
        if "period" not in df.columns and not p.group:
            headline = f"The {label} is **{_fmt(df['value'].iloc[0])}**"
            if "rows_used" in df.columns:
                headline += f", from {int(df['rows_used'].iloc[0]):,} rows"
            headline += "."
        elif p.group and "period" not in df.columns:
            top = df.iloc[0]
            word = "lowest" if p.ascending else "highest"
            headline = f"**{top[p.group]}** has the {word} {label}: **{_fmt(top['value'])}**"
            if "share_pct" in df.columns:
                headline += f" ({top['share_pct']}% of the total)"
            headline += "."
            if len(df) == 2:
                other = df.iloc[1]
                headline += f" {other[p.group]} has {_fmt(other['value'])}."
            elif len(df) > 2 and not p.headline_one:
                last = df.iloc[-1]
                headline += f" {last[p.group]} is {'highest' if p.ascending else 'lowest'} at {_fmt(last['value'])}."
        elif "period" in df.columns and not p.group and p.headline_one:
            pick = df.loc[df["value"].idxmin() if p.ascending else df["value"].idxmax()]
            headline = (f"**{_period(pick['period'], p.grain)}** had the {'lowest' if p.ascending else 'highest'} "
                        f"{label}: **{_fmt(pick['value'])}**.")
        elif "period" in df.columns and not p.group:
            first, last = df.iloc[0], df.iloc[-1]
            best = df.loc[df["value"].idxmax()]
            change = (last["value"] - first["value"]) / first["value"] * 100 if first["value"] else None
            headline = (f"From {_period(first['period'], p.grain)} to {_period(last['period'], p.grain)}, "
                        f"{label} went from {_fmt(first['value'])} to {_fmt(last['value'])}")
            headline += f" ({change:+.0f}%)." if change is not None else "."
            headline += f" The best {p.grain} was {_period(best['period'], p.grain)} at {_fmt(best['value'])}."
            if p.grain and len(df) > 1:
                headline += f" Note: the last {p.grain} may be incomplete."
        notes = []
        for line in self.audit.get("sensitivity", []):
            if p.group and f"leading {p.group} changes" in line:
                notes.append("Caution: " + line.replace("Excluding", "excluding", 1) + " See the Auditor's notes on the whiteboard.")
        if p.grain and p.date_col and "quality_flags" in self.types:
            bad = self.ws.query(f"SELECT COUNT(*) AS n FROM clean WHERE quality_flags LIKE {_lit('%invalid ' + p.date_col + '%')}")
            n = int(bad["n"][0]) if len(bad) else 0
            if n:
                notes.append(f"{n} row(s) with an impossible date are counted in overall totals but left out of "
                             f"this {p.grain}ly breakdown.")
        if notes:
            headline = (headline + "\n\n" + " ".join(notes)).strip()
        show = df.copy()
        if "period" in show.columns:
            show["period"] = show["period"].map(lambda v: _period(v, p.grain))
        return f"{headline}\n\n{reading}\n\n{_table(show)}".strip()

    def _chart(self, p: Plan, df: pd.DataFrame) -> dict[str, Any] | None:
        if len(df) < 2:
            return None
        if "period" in df.columns:
            spec = {"title": f"{getattr(p, '_label', 'value')} per {p.grain}", "chart": "line", "x": "period",
                    "y": "value", "agg": "sum", "color": p.group if p.group and df[p.group].nunique() <= 8 else None,
                    "time_grain": p.grain, "top_n": None, "why": ""}
        elif p.group:
            spec = {"title": f"{getattr(p, '_label', 'value')} by {p.group}", "chart": "bar", "x": p.group,
                    "y": "value", "agg": "sum", "color": None, "time_grain": None, "top_n": None, "why": ""}
        else:
            return None
        return spec

    def _missing(self) -> Reply:
        rows = []
        n = self.ws.row_count("clean")
        for s in self.ws.column_stats("clean"):
            rows.append({"column": s["column"], "missing": s["missing"], "missing_pct": s["missing_pct"]})
        df = pd.DataFrame(rows).sort_values("missing", ascending=False)
        worst = df.iloc[0]
        if worst["missing"] == 0:
            return Reply(text=f"No missing values left in the cleaned table ({n:,} rows).", df=df)
        return Reply(text=f"**{worst['column']}** has the most missing values: {worst['missing']:,} "
                          f"({worst['missing_pct']}%) out of {n:,} rows.\n\n" + _table(df), df=df)

    def _overview(self) -> Reply:
        n = self.ws.row_count("clean")
        lines = [f"The cleaned table has **{n:,} rows** and {len(self.types)} columns."]
        if self.main_measure:
            v = self.ws.query(f"SELECT SUM({_q(self.main_measure)}) s, AVG({_q(self.main_measure)}) a FROM clean")
            lines.append(f"Total {self.main_measure} is **{_fmt(v['s'][0])}**, about {_fmt(v['a'][0])} per row.")
        if self.dates:
            d = self.ws.query(f"SELECT MIN({_q(self.dates[0])}) lo, MAX({_q(self.dates[0])}) hi FROM clean")
            lines.append(f"{self.dates[0]} runs from {d['lo'][0]:%d %b %Y} to {d['hi'][0]:%d %b %Y}.")
        for c in self.categories[:3]:
            top = self.ws.query(f"SELECT {_q(c)} AS v, COUNT(*) n FROM clean GROUP BY 1 ORDER BY 2 DESC LIMIT 1")
            if len(top):
                lines.append(f"Most common {c}: {top['v'][0]} ({int(top['n'][0]):,} rows).")
        return Reply(text=" ".join(lines))


HELP = ("In offline mode I can answer questions like:\n"
        "- total Amount by Province\n- top 3 products by revenue\n- which channel has the most orders\n"
        "- revenue per month / sales growth over time\n- average Amount in Gauteng in 2025\n"
        "- Gauteng vs Western Cape revenue\n- share of revenue by Channel\n- how many unique products\n"
        "- summary / missing values\n\nYou can also type SQL against the table `clean`. "
        "Add an ANTHROPIC_API_KEY to ask anything in plain language.")


def _fmt(v: Any) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f"{f:,.0f}" if f.is_integer() else f"{f:,.2f}"


def _period(v: Any, grain: str | None) -> str:
    ts = pd.Timestamp(v)
    return {"year": f"{ts:%Y}", "quarter": f"{ts.year} Q{ts.quarter}", "month": f"{ts:%b %Y}",
            "week": f"week of {ts:%d %b %Y}", "day": f"{ts:%d %b %Y}"}.get(grain or "month", f"{ts:%Y-%m-%d}")


def _table(df: pd.DataFrame, rows: int = 15) -> str:
    return df.head(rows).to_markdown(index=False, floatfmt=",.2f")
