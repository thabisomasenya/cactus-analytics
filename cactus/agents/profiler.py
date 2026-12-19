"""Profiler agent: works out what kind of data this is and what each column means."""

from __future__ import annotations

import json
import re
from typing import Any

import pandas as pd

from .. import config
from ..engine import Workspace
from ..llm import LLM
from ..repair import repair
from ..whiteboard import Whiteboard

AGENT = "Profiler"

ROLES = ["id", "date", "category", "measure", "currency", "percentage", "text", "email",
         "phone", "location", "boolean", "other"]
TYPES = ["integer", "float", "date", "datetime", "string", "boolean"]

SCHEMA = {
    "type": "object",
    "properties": {
        "dataset_type": {"type": "string", "description": "e.g. sales transactions, HR records, inventory"},
        "description": {"type": "string"},
        "row_grain": {"type": "string", "description": "What one row represents"},
        "columns": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "column": {"type": "string"},
                    "role": {"type": "string", "enum": ROLES},
                    "target_type": {"type": "string", "enum": TYPES},
                    "meaning": {"type": "string"},
                },
                "required": ["column", "role", "target_type", "meaning"],
                "additionalProperties": False,
            },
        },
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "column": {"type": "string"},
                    "issue": {"type": "string"},
                    "why_it_matters": {"type": "string"},
                },
                "required": ["column", "issue", "why_it_matters"],
                "additionalProperties": False,
            },
        },
        "suggested_questions": {"type": "array", "items": {"type": "string"}},
        "reasoning": {"type": "string", "description": "Short explanation of how you decided the dataset type"},
    },
    "required": ["dataset_type", "description", "row_grain", "columns", "issues",
                 "suggested_questions", "reasoning"],
    "additionalProperties": False,
}

SYSTEM = (
    "You are the Profiler in a team of data agents that prepare business data for analysis. "
    "You see a table's schema, per-column statistics and a few sample rows, never the full data. "
    "Decide what kind of business data it is, what one row represents, the role and correct type "
    "of every column, and the data quality issues a cleaner should fix. Use the exact column names "
    "given. Be concrete and brief: other agents and a business user will read your notes."
)


def run(ws: Workspace, board: Whiteboard, llm: LLM | None) -> dict[str, Any]:
    stats = ws.column_stats("raw")
    rows = ws.row_count("raw")
    dups = ws.duplicate_rows("raw")
    board.write(
        AGENT, "Measured the raw table",
        "I need facts about the data before deciding anything, and stats are far cheaper to read than every row.",
        detail=f"{rows:,} rows, {len(stats)} columns, {dups} exact duplicate rows.",
        code='DESCRIBE raw; SELECT COUNT(*) FROM raw; -- plus per-column missing/distinct/min/max',
    )

    if llm is not None:
        prompt = json.dumps({
            "row_count": rows,
            "duplicate_rows": dups,
            "column_stats": stats,
            "sample_rows": ws.sample(config.SAMPLE_ROWS, "raw"),
        }, default=str)
        profile = repair(llm.json(AGENT, config.PROFILER, SYSTEM, prompt, SCHEMA), SCHEMA)
        profile = _reconcile(profile, stats, ws)
    else:
        profile = heuristic_profile(ws, stats)

    profile["row_count"] = rows
    profile["duplicate_rows"] = dups

    board.write(
        AGENT, f"Identified the data as: {profile['dataset_type']}",
        profile.get("reasoning") or "Based on the column names, types and sample values.",
        detail=f"{profile['description']} One row = {profile['row_grain']}.",
        kind="finding",
    )
    roles = ", ".join(f"{c['column']} ({c['role']}, {c['target_type']})" for c in profile["columns"])
    board.write(AGENT, "Classified every column", "Each later step depends on knowing what a column means.",
                detail=roles)
    for issue in profile["issues"]:
        board.write(AGENT, f"Flagged an issue in '{issue['column']}'", issue["why_it_matters"],
                    detail=issue["issue"], kind="warning")
    return profile


def _reconcile(profile: dict[str, Any], stats: list[dict[str, Any]], ws: Workspace) -> dict[str, Any]:
    """Keep only real columns, and fill in any the model skipped or left incomplete with the rule-based
    guess, so later agents never act on a made-up name or a missing role."""
    df = ws.df("raw")
    names = [s["column"] for s in stats]
    given = {c["column"]: c for c in (profile.get("columns") or []) if c.get("column") in names}
    columns = []
    for s in stats:
        guess = _guess_column(s, df[s["column"]])
        c = given.get(s["column"]) or {}
        columns.append({k: c.get(k) or guess[k] for k in ("column", "role", "target_type", "meaning")})
    profile["columns"] = columns
    profile["issues"] = [i for i in (profile.get("issues") or [])
                         if i.get("issue") and (i.get("column") in names or i.get("column") == "*")]
    for i in profile["issues"]:
        i["why_it_matters"] = i.get("why_it_matters") or "It can make totals or groups wrong."
    profile["dataset_type"] = profile.get("dataset_type") or "tabular business data"
    profile["description"] = profile.get("description") or ""
    profile["row_grain"] = profile.get("row_grain") or "one record"
    profile["suggested_questions"] = [q for q in (profile.get("suggested_questions") or []) if q]
    return profile


# ---------------- offline heuristics ----------------

_DATE_WORDS = re.compile(r"date|time|day|month|year|created|updated|_at$|_on$", re.I)
_ID_WORDS = re.compile(r"(^id$|_id$|^id_|number$|_no$|code$|sku|invoice|order)", re.I)
_MONEY_WORDS = re.compile(r"price|amount|revenue|sales|cost|total|salary|fee|value|profit|spend|rand|zar|usd", re.I)
_LOC_WORDS = re.compile(r"city|province|region|country|town|suburb|state|location|branch|store", re.I)
_BOOL_WORDS = {"yes", "no", "true", "false", "y", "n", "t", "f", "1", "0"}
_MONEY_VALUE = re.compile(r"^\s*[-(]?\s*(R|ZAR|\$|USD|€|£)\s?[\d,. ]+\)?\s*$", re.I)


_YEAR_FIRST = re.compile(r"^\s*\d{4}[-/.]\d{1,2}[-/.]\d{1,2}")


def parse_dates(s: pd.Series, dayfirst: bool = True) -> pd.Series:
    """Parse mixed date formats. Year-first values (2026-04-01, 2026/04/18) are read as year-month-day;
    everything else (18/01/2026) day-first by default, as is usual in South Africa. Impossible dates
    such as 31/02/2026 become missing."""
    text = s.astype(str).where(s.notna())
    year_first = text.str.match(_YEAR_FIRST, na=False)
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    if year_first.any():
        out[year_first] = pd.to_datetime(text[year_first].str.replace(r"[/.]", "-", regex=True),
                                         errors="coerce", format="mixed", yearfirst=True, dayfirst=False)
    rest = ~year_first & text.notna()
    if rest.any():
        out[rest] = pd.to_datetime(text[rest], errors="coerce", format="mixed", dayfirst=dayfirst)
    return out


def numeric_share(s: pd.Series) -> float:
    vals = s.dropna().astype(str)
    if not len(vals):
        return 0.0
    parsed = pd.to_numeric(vals.map(strip_number), errors="coerce")
    return float(parsed.notna().mean())


def date_share(s: pd.Series) -> float:
    vals = s.dropna().astype(str)
    if not len(vals) or numeric_share(s) > 0.9:
        return 0.0
    parsed = parse_dates(vals)
    return float(parsed.notna().mean())


def strip_number(v: Any) -> str:
    t = str(v).strip()
    neg = t.startswith("(") and t.endswith(")")
    t = re.sub(r"(?i)^(r|zar|usd)\s?", "", t.strip("()"))
    t = re.sub(r"[\s,$€£%]", "", t)
    t = re.sub(r"(?i)(r|zar|usd)$", "", t)
    return f"-{t}" if neg and t and not t.startswith("-") else t


def _guess_column(stat: dict[str, Any], s: pd.Series | None) -> dict[str, Any]:
    name = stat["column"]
    dtype = stat["dtype"]
    role, target = "other", "string"
    if s is not None:
        nshare = numeric_share(s) if dtype in ("object", "str", "string") else 1.0
        lowered = set(s.dropna().astype(str).str.strip().str.lower().unique())
        if pd.api.types.is_bool_dtype(s) or (lowered and lowered <= _BOOL_WORDS and not lowered <= {"0", "1"}):
            role, target = "boolean", "boolean"
        elif pd.api.types.is_numeric_dtype(s) or nshare >= 0.8:
            if _ID_WORDS.search(name):
                role, target = "id", "string"
            else:
                is_int = pd.api.types.is_integer_dtype(s)
                is_money = _MONEY_WORDS.search(name) or s.dropna().astype(str).str.match(_MONEY_VALUE).mean() > 0.3
                pct = "%" in "".join(s.dropna().astype(str).head(50)) or re.search(r"pct|percent|rate|margin", name, re.I)
                role = "currency" if is_money else "percentage" if pct else "measure"
                target = "integer" if is_int and not is_money else "float"
        elif _DATE_WORDS.search(name) or date_share(s) >= 0.8:
            role, target = "date", "date"
        elif s.dropna().astype(str).str.contains("@").mean() > 0.8:
            role = "email"
        elif _ID_WORDS.search(name):
            role = "id"
        elif _LOC_WORDS.search(name):
            role = "location"
        elif stat["distinct"] <= max(20, 0.2 * max(1, len(s))):
            role = "category"
        else:
            role = "text"
    return {"column": name, "role": role, "target_type": target, "meaning": f"Column '{name}'"}


_HEADLINE = re.compile(r"revenue|sales|turnover|amount|total|income|value", re.I)


def rank_measures(columns: list[str], roles: dict[str, str]) -> list[str]:
    """Order money/measure columns so the headline figure (revenue, sales, amount) comes first,
    ahead of inputs like unit price."""
    def key(c: str) -> tuple:
        return (c.endswith("_recorded"), roles.get(c) != "currency", not _HEADLINE.search(c),
                bool(re.search(r"price|cost|rate|discount", c, re.I)))
    return sorted(columns, key=key)


def heuristic_profile(ws: Workspace, stats: list[dict[str, Any]]) -> dict[str, Any]:
    df = ws.df("raw")
    cols = [_guess_column(s, df[s["column"]]) for s in stats]
    names = " ".join(df.columns).lower()
    if re.search(r"sale|revenue|order|invoice|price|quantity|qty", names):
        kind = "sales / transaction records"
    elif re.search(r"employee|salary|department|hire", names):
        kind = "HR / employee records"
    elif re.search(r"stock|inventory|sku|warehouse", names):
        kind = "inventory records"
    elif re.search(r"customer|email|phone|signup", names):
        kind = "customer records"
    else:
        kind = "tabular business data"

    issues = []
    for s, c in zip(stats, cols):
        col = df[s["column"]]
        if s["missing"]:
            issues.append({"column": s["column"], "issue": f"{s['missing']} missing values ({s['missing_pct']}%)",
                           "why_it_matters": "Missing values skew totals and averages if they are not handled."})
        if c["target_type"] in ("float", "integer") and not pd.api.types.is_numeric_dtype(col):
            issues.append({"column": s["column"], "issue": "Numbers are stored as text (symbols, commas or spaces)",
                           "why_it_matters": "They cannot be summed or averaged until converted."})
        if c["target_type"] == "date" and not pd.api.types.is_datetime64_any_dtype(col):
            issues.append({"column": s["column"], "issue": "Dates are stored as text, possibly in mixed formats",
                           "why_it_matters": "Trends over time need real dates."})
        if c["role"] in ("category", "location") and col.dtype == object:
            vals = col.dropna().astype(str)
            if vals.str.strip().str.lower().nunique() < vals.nunique():
                issues.append({"column": s["column"], "issue": "Same values written in different ways (case or spaces)",
                               "why_it_matters": "Groups would split, e.g. 'Gauteng' and 'gauteng ' counted apart."})
    if ws.duplicate_rows("raw"):
        issues.append({"column": "*", "issue": f"{ws.duplicate_rows('raw')} exact duplicate rows",
                       "why_it_matters": "Duplicates double count totals."})

    measures = [c["column"] for c in cols if c["role"] in ("measure", "currency")]
    measures = rank_measures(measures, {c["column"]: c["role"] for c in cols})
    cats = [c["column"] for c in cols if c["role"] in ("category", "location")]
    dates = [c["column"] for c in cols if c["role"] == "date"]
    questions = []
    if measures and cats:
        questions.append(f"What is the total {measures[0]} by {cats[0]}?")
    if measures and dates:
        questions.append(f"How has {measures[0]} changed over time?")
    if cats:
        questions.append(f"Which {cats[0]} has the most rows?")

    return {
        "dataset_type": kind,
        "description": f"A table of {kind} with {len(df.columns)} columns.",
        "row_grain": "one record",
        "columns": cols,
        "issues": issues,
        "suggested_questions": questions,
        "reasoning": "Offline mode: inferred from column names and value patterns without an LLM.",
    }
