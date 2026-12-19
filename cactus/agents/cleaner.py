"""Cleaner agent: plans the cleaning, then code carries it out.

The model chooses from a fixed menu of operations instead of writing free-form code.
That keeps cleaning safe to run on client data without a sandbox, makes every step
repeatable, and lets the whiteboard show exactly what changed.
"""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd

from .. import config
from ..engine import Workspace
from ..llm import LLM
from ..repair import repair
from ..whiteboard import Whiteboard
from .profiler import parse_dates, strip_number

AGENT = "Cleaner"

OPS = ["trim_whitespace", "standardise_case", "to_number", "to_date", "to_boolean", "map_values",
       "fill_missing", "drop_rows_missing", "drop_duplicates", "rename_column", "drop_column",
       "flag_outliers"]

_nullable_str = {"anyOf": [{"type": "string"}, {"type": "null"}]}

SCHEMA = {
    "type": "object",
    "properties": {
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "op": {"type": "string", "enum": OPS},
                    "column": _nullable_str,
                    "why": {"type": "string"},
                    "case": {"anyOf": [{"type": "string", "enum": ["lower", "upper", "title"]}, {"type": "null"}]},
                    "dayfirst": {"anyOf": [{"type": "boolean"}, {"type": "null"}]},
                    "strategy": {"anyOf": [{"type": "string", "enum": ["median", "mean", "mode", "constant"]},
                                           {"type": "null"}]},
                    "value": _nullable_str,
                    "new_name": _nullable_str,
                    "mapping": {
                        "anyOf": [
                            {"type": "array", "items": {
                                "type": "object",
                                "properties": {"from": {"type": "string"}, "to": {"type": "string"}},
                                "required": ["from", "to"], "additionalProperties": False}},
                            {"type": "null"},
                        ]
                    },
                },
                "required": ["op", "column", "why", "case", "dayfirst", "strategy", "value", "new_name", "mapping"],
                "additionalProperties": False,
            },
        },
        "summary": {"type": "string"},
    },
    "required": ["steps", "summary"],
    "additionalProperties": False,
}

SYSTEM = (
    "You are the Cleaner in a team of data agents. From the Profiler's findings, column stats and "
    "sample rows, write an ordered cleaning plan using only the listed operations. Fix what would "
    "make analysis wrong: numbers stored as text, text dates, inconsistent spelling or case in "
    "categories, duplicates, and missing values. Do not invent data: prefer leaving a value missing "
    "or filling a category with 'Unknown' over guessing a number, and only fill numeric gaps with a "
    "median when the column is not a money total. Put type conversions before fills. For each step, "
    "say why in one sentence a business user would understand. Set fields an operation does not use "
    "to null. South African data often writes dates day-first and money as 'R1 200,00' or 'R1,200'."
)


def run(ws: Workspace, board: Whiteboard, llm: LLM | None, profile: dict[str, Any]) -> dict[str, Any]:
    if llm is not None:
        prompt = json.dumps({
            "profile": {k: profile[k] for k in ("dataset_type", "row_grain", "columns", "issues")},
            "duplicate_rows": profile.get("duplicate_rows", 0),
            "column_stats": ws.column_stats("raw"),
            "sample_rows": ws.sample(config.SAMPLE_ROWS, "raw"),
            "operations": OPS,
        }, default=str)
        plan = repair(llm.json(AGENT, config.CLEANER, SYSTEM, prompt, SCHEMA), SCHEMA)
        plan["steps"] = [{**st, "why": st.get("why") or "Part of the cleaning plan."}
                         for st in (plan.get("steps") or []) if st.get("op")]
        plan["summary"] = plan.get("summary") or "Cleaning plan from the model."
    else:
        plan = heuristic_plan(ws.df("raw"), profile)

    board.write(AGENT, "Wrote a cleaning plan", plan["summary"],
                detail=f"{len(plan['steps'])} steps planned.")

    df = ws.df("raw")
    before_rows = len(df)
    applied = []
    for step in plan["steps"]:
        col = step.get("column")
        numeric_col = col in df.columns and (pd.api.types.is_numeric_dtype(df[col]) or
                                             next((c["target_type"] for c in profile["columns"] if c["column"] == col),
                                                  "") in ("float", "integer"))
        if step["op"] == "fill_missing" and (numeric_col or step.get("strategy") in ("median", "mean")):
            board.write(AGENT, f"Skipped filling '{col}'",
                        "Filling missing numbers would invent figures; they stay missing and drop out of totals.",
                        kind="warning")
            continue
        if step["op"] == "drop_rows_missing" and numeric_col:
            board.write(AGENT, f"Skipped dropping rows with missing '{col}'",
                        "Those rows still hold other valid facts. Missing numbers drop out of totals on their own, "
                        "and the Auditor can recalculate derived values.", kind="warning")
            continue
        try:
            df, changed, code = apply_step(df, step)
        except Exception as e:  # a bad step should not stop the rest of the plan
            board.write(AGENT, f"Skipped {step['op']} on '{step.get('column')}'",
                        f"It could not be applied safely: {e}", kind="warning")
            continue
        applied.append({**step, "changed": changed})
        board.write(AGENT, _label(step), step["why"], detail=changed, code=code)

    from . import auditor  # rule-based checks run whatever model wrote the plan
    df, findings = auditor.run(df, ws.df("raw"), profile, board)

    ws.set_clean(df)
    board.write(AGENT, "Saved the cleaned table",
                "Every later answer uses the cleaned table, so totals and groups are consistent.",
                detail=f"{before_rows:,} rows in, {len(df):,} rows out, {len(df.columns)} columns.",
                code="CREATE TABLE clean AS <raw after the steps above>")
    return {"plan": plan, "applied": applied, "rows_before": before_rows, "rows_after": len(df), "audit": findings}


def _label(step: dict[str, Any]) -> str:
    col = step.get("column")
    names = {
        "trim_whitespace": "Trimmed spaces", "standardise_case": "Standardised case",
        "to_number": "Converted to numbers", "to_date": "Converted to dates",
        "to_boolean": "Converted to yes/no", "map_values": "Merged spelling variants",
        "fill_missing": "Filled missing values", "drop_rows_missing": "Dropped rows with missing values",
        "drop_duplicates": "Removed duplicate rows", "rename_column": "Renamed column",
        "drop_column": "Dropped column", "flag_outliers": "Flagged outliers",
    }
    label = names.get(step["op"], step["op"])
    return f"{label} in '{col}'" if col else label


def apply_step(df: pd.DataFrame, step: dict[str, Any]) -> tuple[pd.DataFrame, str, str]:
    op, col = step["op"], step.get("column")
    if op not in ("drop_duplicates",) and (col is None or col not in df.columns):
        raise ValueError(f"column '{col}' does not exist")
    df = df.copy()

    if op == "trim_whitespace":
        s = df[col]
        new = s.map(lambda v: " ".join(v.split()) if isinstance(v, str) else v)
        new = new.replace("", np.nan)
        n = int((s.astype(str) != new.astype(str)).sum())
        df[col] = new
        return df, f"{n} values changed.", f"df['{col}'] = df['{col}'].str.strip()  # also collapses inner spaces"

    if op == "standardise_case":
        case = step.get("case") or "title"
        s = df[col]
        fn = {"lower": str.lower, "upper": str.upper, "title": str.title}[case]
        new = s.map(lambda v: fn(v) if isinstance(v, str) else v)
        n = int((s.astype(str) != new.astype(str)).sum())
        df[col] = new
        return df, f"{n} values changed; {s.nunique()} distinct before, {new.nunique()} after.", \
            f"df['{col}'] = df['{col}'].str.{case}()"

    if op == "to_number":
        s = df[col]
        new = pd.to_numeric(s.map(lambda v: strip_number(v) if pd.notna(v) else v), errors="coerce")
        failed = int((s.notna() & new.isna()).sum())
        df[col] = new
        note = f" {failed} values could not be read as numbers and are now missing." if failed else ""
        return df, f"Now numeric.{note}", f"df['{col}'] = pd.to_numeric(df['{col}'].str.replace(r'[R,\\s%]', ''), errors='coerce')"

    if op == "to_date":
        s = df[col]
        dayfirst = True if step.get("dayfirst") is None else bool(step["dayfirst"])
        new = parse_dates(s, dayfirst=dayfirst)
        failed = int((s.notna() & new.isna()).sum())
        df[col] = new
        rng = f"{new.min():%Y-%m-%d} to {new.max():%Y-%m-%d}" if new.notna().any() else "no valid dates"
        note = f" {failed} values could not be read as dates." if failed else ""
        return df, f"Range {rng}.{note}", f"df['{col}'] = parse_dates(df['{col}'])  # year-first as Y-M-D, others day-first={dayfirst}"

    if op == "to_boolean":
        truthy = {"yes", "y", "true", "t", "1"}
        falsy = {"no", "n", "false", "f", "0"}
        df[col] = df[col].map(lambda v: True if str(v).strip().lower() in truthy
                              else False if str(v).strip().lower() in falsy else None)
        return df, "Now yes/no.", f"df['{col}'] = df['{col}'].map({{'yes': True, 'no': False, ...}})"

    if op == "map_values":
        mapping = {m["from"]: m["to"] for m in (step.get("mapping") or [])}
        if not mapping:
            raise ValueError("no mapping given")
        n = int(df[col].isin(mapping.keys()).sum())
        df[col] = df[col].replace(mapping)
        return df, f"{n} values remapped: " + ", ".join(f"'{k}' to '{v}'" for k, v in list(mapping.items())[:8]), \
            f"df['{col}'] = df['{col}'].replace({json.dumps(mapping)[:300]})"

    if op == "fill_missing":
        strategy = step.get("strategy") or "constant"
        n = int(df[col].isna().sum())
        if strategy in ("median", "mean"):
            if not pd.api.types.is_numeric_dtype(df[col]):
                raise ValueError(f"{strategy} needs a numeric column")
            fill = getattr(df[col], strategy)()
        elif strategy == "mode":
            modes = df[col].mode()
            fill = modes.iloc[0] if len(modes) else None
        else:
            fill = step.get("value") if step.get("value") is not None else "Unknown"
            if pd.api.types.is_numeric_dtype(df[col]):
                fill = float(fill)
        df[col] = df[col].fillna(fill)
        return df, f"{n} missing values filled with {strategy} ({fill!r}).", f"df['{col}'] = df['{col}'].fillna({fill!r})"

    if op == "drop_rows_missing":
        before = len(df)
        df = df[df[col].notna()]
        return df, f"{before - len(df)} rows removed.", f"df = df[df['{col}'].notna()]"

    if op == "drop_duplicates":
        before = len(df)
        df = df.drop_duplicates(subset=[col] if col and col in df.columns else None)
        return df, f"{before - len(df)} duplicate rows removed.", "df = df.drop_duplicates()"

    if op == "rename_column":
        new_name = step.get("new_name")
        if not new_name:
            raise ValueError("no new name given")
        df = df.rename(columns={col: new_name})
        return df, f"'{col}' is now '{new_name}'.", f"df = df.rename(columns={{'{col}': '{new_name}'}})"

    if op == "drop_column":
        df = df.drop(columns=[col])
        return df, "Column removed.", f"df = df.drop(columns=['{col}'])"

    if op == "flag_outliers":
        s = df[col]
        if not pd.api.types.is_numeric_dtype(s):
            raise ValueError("outliers need a numeric column")
        q1, q3 = s.quantile(0.25), s.quantile(0.75)
        iqr = q3 - q1
        flag = (s < q1 - 1.5 * iqr) | (s > q3 + 1.5 * iqr)
        df[f"{col}_outlier"] = flag
        return df, f"{int(flag.sum())} rows flagged in new column '{col}_outlier' (kept, not deleted).", \
            f"df['{col}_outlier'] = ~df['{col}'].between(Q1 - 1.5*IQR, Q3 + 1.5*IQR)"

    raise ValueError(f"unknown operation {op}")


# ---------------- offline heuristics ----------------

def _step(op: str, column: str | None, why: str, **kw: Any) -> dict[str, Any]:
    base = {"op": op, "column": column, "why": why, "case": None, "dayfirst": None,
            "strategy": None, "value": None, "new_name": None, "mapping": None}
    base.update(kw)
    return base


# Common South African spellings, so offline mode can merge them too.
KNOWN_ALIASES = {
    "gp": "Gauteng", "wc": "Western Cape", "kzn": "KwaZulu-Natal", "kwazulu natal": "KwaZulu-Natal",
    "ec": "Eastern Cape", "nc": "Northern Cape", "fs": "Free State", "mp": "Mpumalanga", "lp": "Limpopo",
    "nw": "North West", "jhb": "Johannesburg", "joburg": "Johannesburg", "cpt": "Cape Town", "pta": "Pretoria",
    "dbn": "Durban",
}


def variant_mapping(s: pd.Series) -> dict[str, str]:
    """Map every spelling of a value to its most common spelling (after trimming), plus known aliases."""
    vals = s.dropna().astype(str).map(lambda v: " ".join(v.split()))
    vals = vals[vals != ""]
    canonical: dict[str, str] = {}
    for key, group in vals.groupby(vals.str.lower()):
        counts = group.value_counts()
        # Prefer a properly capitalised spelling ("Gauteng") over "gauteng" or "GAUTENG".
        ranked = sorted(counts.index, key=lambda v: (v == v.lower() or v == v.upper(), -counts[v]))
        canonical[key] = ranked[0]
    for alias, target in KNOWN_ALIASES.items():
        if alias in canonical and target.lower() in canonical:
            canonical[alias] = canonical[target.lower()]
    mapping = {}
    for v in vals.unique():
        target = canonical[v.lower()]
        if v != target:
            mapping[v] = target
    return mapping


def heuristic_plan(df: pd.DataFrame, profile: dict[str, Any]) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    for c in profile["columns"]:
        col, role, target = c["column"], c["role"], c["target_type"]
        s = df[col]
        is_text = s.dtype == object or str(s.dtype).startswith("str")
        if is_text and (s.dropna().astype(str).map(lambda v: " ".join(v.split())) != s.dropna().astype(str)).any():
            steps.append(_step("trim_whitespace", col, "Stray spaces make identical values look different."))
        if target in ("float", "integer") and is_text:
            steps.append(_step("to_number", col, "The numbers are stored as text, so they cannot be added up yet."))
        elif target in ("date", "datetime") and not pd.api.types.is_datetime64_any_dtype(s):
            steps.append(_step("to_date", col, "Real dates are needed to look at trends over time.", dayfirst=True))
        elif target == "boolean" and not pd.api.types.is_bool_dtype(s):
            steps.append(_step("to_boolean", col, "Yes/no values written in different ways should mean the same thing."))
        elif role in ("category", "location") and is_text:
            mapping = variant_mapping(s)
            if mapping:
                steps.append(_step("map_values", col,
                                   "The same group is written in different ways, which would split its totals.",
                                   mapping=[{"from": k, "to": v} for k, v in mapping.items()]))
        if role in ("category", "location") and s.isna().any():
            steps.append(_step("fill_missing", col, "Missing groups are labelled so they still show up in counts.",
                               strategy="constant", value="Unknown"))
    if profile.get("duplicate_rows"):
        steps.append(_step("drop_duplicates", None, "Exact duplicate rows would double count totals."))
    return {"steps": steps, "summary": "Offline mode: standard fixes for spacing, types, spelling and duplicates."}
