"""Auditor agent: rule-based data quality checks that run after the Cleaner, whatever model is used.

A model's cleaning plan can miss things, and a free model misses more. These checks are
plain code, so they behave the same with Claude, a free model, or offline mode:

  1. Exact duplicates are removed; rows identical except for their ID are flagged for review.
  2. Category spellings are merged: case and spacing ("In Store", "In-store"), known aliases
     ("JHB", "pta"), abbreviations and typos ("cofee").
  3. Values outside their valid range are excluded (set to missing, never guessed): zero or
     negative quantities and prices, discounts outside 0-1, ratings outside their scale.
  4. Impossible dates (31/02/2026) are flagged; the row is kept for totals.
  5. Derived columns are recalculated from their inputs (revenue = units x price x (1 - discount))
     when the data shows that formula holds; the recorded value is kept beside it for audit.
  6. Extreme values are flagged, not removed, and a sensitivity check shows whether
     excluding them changes the totals or which group leads.

Every finding goes on the whiteboard with the affected row IDs. The raw table is never
changed, so every source value stays available.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

import numpy as np
import pandas as pd

from ..whiteboard import Whiteboard
from .cleaner import KNOWN_ALIASES
from .profiler import parse_dates, strip_number

AGENT = "Auditor"

QTY = re.compile(r"(qty|quantity|units|unit_sold|units_sold|items|volume|pieces)", re.I)
PRICE = re.compile(r"(price|unit_cost|rate_per|cost_per|unit_value)", re.I)
DISCOUNT = re.compile(r"(discount|disc\b|rebate|markdown)", re.I)
RATING = re.compile(r"(rating|score|stars|satisfaction|nps)", re.I)
DERIVED = re.compile(r"(revenue|total|amount|sales|value|turnover|gross|net)", re.I)
ID = re.compile(r"(^id$|_id$|^id_|transaction|order.?(id|no|number)|invoice|receipt|reference|ref$)", re.I)

FLAGS = "quality_flags"


def _key(v: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v).lower())


def _is_subsequence(short: str, long: str) -> bool:
    it = iter(long)
    return all(ch in it for ch in short)


class Audit:
    def __init__(self, df: pd.DataFrame, raw: pd.DataFrame, profile: dict[str, Any], board: Whiteboard):
        self.df = df.copy()
        self.raw = raw
        self.profile = profile
        self.board = board
        self.roles = {c["column"]: c["role"] for c in profile.get("columns", [])}
        self.flags: dict[Any, list[str]] = {}
        self.id_col = self._find_id()
        self.findings: dict[str, Any] = {}

    # ---------- helpers ----------

    def _find_id(self) -> str | None:
        n = len(self.raw)
        for c in self.raw.columns:
            if (self.roles.get(c) == "id" or ID.search(c)) and self.raw[c].nunique() >= 0.9 * n:
                return c
        return None

    def ids(self, index: Any, limit: int = 8) -> str:
        idx = list(index)
        if not idx:
            return ""
        if self.id_col:
            labels = [str(self.raw.loc[i, self.id_col]) if i in self.raw.index else f"row {i + 2}" for i in idx]
        else:
            labels = [f"row {i + 2}" for i in idx]  # +2: header line and 1-based rows, as in a spreadsheet
        more = f" and {len(labels) - limit} more" if len(labels) > limit else ""
        return ", ".join(labels[:limit]) + more

    def flag(self, index: Any, text: str) -> None:
        for i in index:
            self.flags.setdefault(i, []).append(text)

    def write(self, action: str, why: str, detail: str = "", kind: str = "step", code: str = "") -> None:
        self.board.write(AGENT, action, why, detail=detail, kind=kind, code=code)

    def numeric(self, col: str) -> pd.Series:
        s = self.df[col]
        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            return s
        conv = pd.to_numeric(s.map(lambda v: strip_number(v) if pd.notna(v) else v), errors="coerce")
        if conv.notna().sum() >= 0.8 * s.notna().sum() and s.notna().any():
            self.df[col] = conv
            return conv
        return s

    def numeric_columns(self) -> list[str]:
        out = []
        for c in self.df.columns:
            if c == FLAGS or self.roles.get(c) in ("id", "date", "category", "location", "text", "email", "phone"):
                continue
            s = self.numeric(c)
            if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
                out.append(c)
        return out

    # ---------- checks ----------

    def duplicates(self) -> None:
        exact = self.raw.index[self.raw.duplicated(keep="first")]
        present = [i for i in exact if i in self.df.index]
        if present:
            self.df = self.df.drop(index=present)
            self.write(f"Removed {len(present)} exact duplicate row(s)",
                       "An identical repeated row would count the same sale twice.",
                       detail=f"Duplicates of: {self.ids(present)}. One copy of each was kept.")
        if self.id_col:
            others = [c for c in self.raw.columns if c != self.id_col]
            sub = self.raw.loc[self.df.index, others]
            mask = sub.duplicated(keep=False) & ~self.raw.loc[self.df.index].duplicated(keep=False)
            look = self.df.index[mask.values]
            if len(look):
                self.flag(look, "possible duplicate")
                self.write(f"Flagged {len(look)} possible duplicates for review",
                           "These rows match in every field except their ID. They were kept because "
                           "different IDs may be separate sales; someone who knows the business should confirm.",
                           detail=self.ids(look), kind="warning")

    def categories(self) -> None:
        for c in list(self.df.columns):
            role = self.roles.get(c)
            s = self.df[c]
            if role not in ("category", "location") and not (role in (None, "other") and s.dtype == object):
                continue
            if s.dtype != object and not str(s.dtype).startswith(("str", "string")):
                continue
            vals = s.dropna().astype(str).map(lambda v: " ".join(v.split()))
            if vals.nunique() > 60 or vals.empty:
                continue
            counts = vals.value_counts()
            n = len(vals)
            # canonical spelling per key: prefer properly capitalised, then most common
            by_key: dict[str, str] = {}
            for k, group in counts.groupby(lambda v: _key(v)):
                spellings = list(group.index)
                spellings.sort(key=lambda v: (v == v.lower() or v == v.upper(), -counts[v]))
                by_key[k] = spellings[0]
            key_counts = counts.groupby(lambda v: _key(v)).sum()
            common = [k for k, cnt in key_counts.items() if cnt >= max(3, 0.02 * n)]
            mapping: dict[str, tuple[str, str]] = {}
            for v in counts.index:
                k = _key(v)
                target_key, why = k, "spelling"
                alias = KNOWN_ALIASES.get(v.strip().lower()) or KNOWN_ALIASES.get(k)
                if alias and _key(alias) in by_key:
                    target_key, why = _key(alias), "known alias"
                elif k not in common and key_counts[k] <= max(2, 0.01 * n):
                    abbrev = [ck for ck in common if len(k) <= 4 and ck[:1] == k[:1] and _is_subsequence(k, ck)]
                    close = difflib.get_close_matches(k, common, n=1, cutoff=0.8) if len(k) >= 4 else []
                    if len(abbrev) == 1:
                        target_key, why = abbrev[0], "abbreviation"
                    elif close:
                        target_key, why = close[0], "likely typo"
                mapping[v] = (by_key[target_key], why)
            changed = {v: t for v, t in mapping.items() if v != t[0]}
            normalised = s.map(lambda x: " ".join(str(x).split()) if pd.notna(x) else x)
            new = normalised.map(lambda x: mapping.get(x, (x, ""))[0] if pd.notna(x) else x)
            spaces = int(((s.astype(str) != normalised.astype(str)) & s.notna()).sum())
            if changed or spaces:
                self.df[c] = new
                parts = []
                for v, (t, why) in changed.items():
                    rows = self.df.index[normalised == v]
                    parts.append(f"'{v}' to '{t}' ({why}; {self.ids(rows, 4)})")
                if spaces:
                    parts.append(f"{spaces} value(s) had extra spaces")
                self.write(f"Merged spelling variants in '{c}'",
                           "Variants of one name would split its totals into separate groups.",
                           detail="; ".join(parts) + f". Now {new.nunique()} distinct values.")

    def ranges(self) -> None:
        for c in self.numeric_columns():
            s = self.df[c]
            valid = s.dropna()
            if valid.empty:
                continue
            bad = pd.Series(False, index=s.index)
            rule = ""
            if QTY.search(c) or PRICE.search(c):
                bad = s.notna() & (s <= 0)
                rule = "must be more than zero"
            elif DISCOUNT.search(c):
                if (valid.between(0, 1)).mean() >= 0.95:
                    bad, rule = s.notna() & ~s.between(0, 1), "must be between 0 and 1 (0% to 100%)"
                elif (valid.between(0, 100)).mean() >= 0.95:
                    bad, rule = s.notna() & ~s.between(0, 100), "must be between 0 and 100"
            elif RATING.search(c):
                for scale in (5, 10, 100):
                    if valid.between(0, scale).mean() >= 0.95:
                        low = 1 if valid.min() >= 1 and (valid >= 1).mean() >= 0.95 else 0
                        bad, rule = s.notna() & ~s.between(low, scale), f"must be on the {low}-{scale} scale"
                        break
            if bad.any():
                rows = s.index[bad]
                shown = ", ".join(f"{self.ids([i], 1)}: {s[i]:g}" for i in rows[:6])
                self.flag(rows, f"invalid {c}")
                self.df.loc[rows, c] = np.nan
                self.write(f"Excluded {len(rows)} invalid value(s) in '{c}'",
                           f"'{c}' {rule}. The values were set to missing rather than guessed, so they "
                           "drop out of totals and averages; the rows themselves are kept.",
                           detail=shown, kind="warning")

    def dates(self) -> None:
        for c in self.df.columns:
            role = self.roles.get(c)
            if role != "date" and not pd.api.types.is_datetime64_any_dtype(self.df[c]):
                continue
            raw_vals = self.raw.loc[self.df.index, c] if c in self.raw.columns else self.df[c]
            if not pd.api.types.is_datetime64_any_dtype(self.df[c]):
                self.df[c] = parse_dates(self.df[c])
            bad = self.df[c].isna() & raw_vals.notna() & (raw_vals.astype(str).str.strip() != "")
            if bad.any():
                rows = self.df.index[bad]
                shown = ", ".join(f"{self.ids([i], 1)}: '{raw_vals[i]}'" for i in rows[:6])
                self.flag(rows, f"invalid {c}")
                self.write(f"Flagged {len(rows)} impossible date(s) in '{c}'",
                           "These dates do not exist on the calendar. The rows still count in overall "
                           "totals but cannot be placed in a month or week.", detail=shown, kind="warning")
            formats = raw_vals.dropna().astype(str).map(
                lambda v: re.sub(r"\d", "9", v.strip())).nunique()
            if formats > 1:
                self.write(f"Read {formats} different date formats in '{c}'",
                           "Year-first dates (2026-01-18) were read as year-month-day and the rest (18/01/2026) "
                           "day-first, as is usual in South Africa.")

    def derived(self) -> None:
        nums = self.numeric_columns()
        qty = next((c for c in nums if QTY.search(c)), None)
        price = next((c for c in nums if PRICE.search(c) and c != qty), None)
        disc = next((c for c in nums if DISCOUNT.search(c)), None)
        if not qty or not price:
            return
        for target in [c for c in nums if DERIVED.search(c) and c not in (qty, price, disc)]:
            raw_target = pd.to_numeric(self.raw.loc[self.df.index, target].map(
                lambda v: strip_number(v) if pd.notna(v) else v), errors="coerce") if target in self.raw else self.df[target]
            q, p = self.df[qty], self.df[price]
            formulas = []
            if disc:
                d = self.df[disc]
                formulas.append((f"{qty} x {price} x (1 - {disc})", q * p * (1 - d)))
            formulas.append((f"{qty} x {price}", q * p))
            for name, calc in formulas:
                testable = calc.notna() & raw_target.notna()
                if testable.sum() < 10:
                    continue
                match = (raw_target - calc).abs() <= np.maximum(0.011, 0.005 * calc.abs())
                share = match[testable].mean()
                if share < 0.8:
                    continue
                recorded = f"{target}_recorded"
                self.df[recorded] = raw_target
                self.df[target] = calc
                self.roles[recorded] = "other"
                mism = self.df.index[testable & ~match]
                filled = self.df.index[raw_target.isna() & calc.notna()]
                dropped = self.df.index[calc.isna()]
                details = [f"The formula matched {share:.0%} of rows, so {target} was recalculated for every row "
                           f"and the original kept in '{recorded}'."]
                if len(mism):
                    worst = sorted(mism, key=lambda i: -abs(raw_target[i] - calc[i]))[:5]
                    details.append(f"{len(mism)} recorded value(s) disagreed with the formula: " + "; ".join(
                        f"{self.ids([i], 1)} recorded {raw_target[i]:,.2f}, should be {calc[i]:,.2f}" for i in worst))
                    self.flag(mism, f"{target} recalculated")
                if len(filled):
                    details.append(f"{len(filled)} missing value(s) filled from the formula: {self.ids(filled)}")
                if len(dropped):
                    details.append(f"{len(dropped)} row(s) have missing or invalid inputs, so {target} is left "
                                   f"empty and they are excluded from totals: {self.ids(dropped)}")
                    self.flag(dropped, f"no {target}")
                self.write(f"Recalculated '{target}' as {name}",
                           f"{target} is derived from other columns, so the inputs are the source of truth. "
                           "A typing error in the recorded total would otherwise distort every chart.",
                           detail=" ".join(details),
                           code=f"df['{target}'] = df['{qty}'] * df['{price}']" + (f" * (1 - df['{disc}'])" if disc and "1 -" in name else ""))
                self.findings["derived"] = {"column": target, "formula": name, "eligible": int(calc.notna().sum())}
                break

    def outliers(self) -> None:
        flagged = pd.Series(False, index=self.df.index)
        notes = []
        for c in self.numeric_columns():
            if c.endswith("_recorded") or RATING.search(c) or DISCOUNT.search(c):
                continue
            s = self.df[c].dropna()
            if len(s) < 20 or s.nunique() < 3:
                continue
            q1, q3, med = s.quantile(0.25), s.quantile(0.75), s.median()
            limit = max(q3 + 3 * (q3 - q1), 5 * abs(med))
            hit = self.df[c].notna() & (self.df[c] > limit)
            if hit.any() and hit.mean() <= 0.02:
                rows = self.df.index[hit]
                notes.append(f"'{c}' above {limit:,.2f} (typical {med:,.2f}): " + ", ".join(
                    f"{self.ids([i], 1)} = {self.df.loc[i, c]:,.2f}" for i in rows[:5]))
                flagged |= hit
        if not flagged.any():
            return
        self.df["is_outlier"] = flagged
        self.roles["is_outlier"] = "boolean"
        rows = self.df.index[flagged]
        self.flag(rows, "outlier")
        self.write(f"Flagged {len(rows)} extreme row(s)",
                   "These values are far outside the usual range. They might be real (a bulk order) or an "
                   "error, so they were kept and marked in the 'is_outlier' column rather than deleted.",
                   detail="; ".join(notes), kind="warning")
        self.sensitivity(rows)

    def sensitivity(self, rows: Any) -> None:
        measure = self.findings.get("derived", {}).get("column")
        if not measure:
            money = [c for c in self.numeric_columns() if self.roles.get(c) == "currency" and not c.endswith("_recorded")]
            measure = money[0] if money else None
        if not measure:
            return
        full, without = self.df, self.df.drop(index=rows)
        lines = [f"Total {measure}: {full[measure].sum():,.2f} with them, {without[measure].sum():,.2f} without."]
        changes = []
        for c in self.df.columns:
            if self.roles.get(c) not in ("category", "location") or self.df[c].nunique() > 30:
                continue
            a = full.groupby(c)[measure].sum()
            b = without.groupby(c)[measure].sum()
            if a.empty or b.empty:
                continue
            la, lb = a.idxmax(), b.idxmax()
            if la != lb:
                changes.append(f"the leading {c} changes from {la} to {lb}")
            else:
                lines.append(f"Leading {c} stays {la}.")
        if changes:
            lines.insert(0, f"Excluding {self.ids(rows)}, " + " and ".join(changes) + ".")
        self.findings["sensitivity"] = lines
        self.write("Checked how much the extreme rows matter",
                   "If removing a few doubtful rows changes the conclusions, answers must say so.",
                   detail=" ".join(lines), kind="finding" if changes else "step")

    def finish(self) -> pd.DataFrame:
        if self.flags:
            self.df[FLAGS] = [", ".join(self.flags.get(i, [])) or None for i in self.df.index]
            self.roles[FLAGS] = "text"
        d = self.findings.get("derived")
        recon = [f"{len(self.raw):,} rows in the file", f"{len(self.df):,} after removing exact duplicates"]
        if d:
            total = self.df[d["column"]].sum()
            recon.append(f"{d['eligible']:,} with usable inputs for {d['column']}, totalling {total:,.2f}")
        self.write("Reconciled the row counts", "Every row is accounted for, so totals can be traced back.",
                   detail="; ".join(recon) + ".")
        return self.df


def run(df: pd.DataFrame, raw: pd.DataFrame, profile: dict[str, Any], board: Whiteboard) -> tuple[pd.DataFrame, dict[str, Any]]:
    a = Audit(df, raw, profile, board)
    a.duplicates()
    a.categories()
    a.dates()
    a.ranges()
    a.derived()
    a.outliers()
    out = a.finish()
    # Describe the columns the audit added, so later agents know what they are.
    known = {c["column"] for c in profile["columns"]}
    meanings = {"is_outlier": ("boolean", "True for extreme rows kept but flagged"),
                FLAGS: ("text", "Data quality notes for the row")}
    for c in out.columns:
        if c not in known:
            role, meaning = meanings.get(c, ("other", "Original recorded value before recalculation"
                                             if c.endswith("_recorded") else f"Column '{c}'"))
            profile["columns"].append({"column": c, "role": role, "target_type": "string", "meaning": meaning})
    return out, a.findings
