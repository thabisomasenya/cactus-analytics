"""The data engine. DuckDB holds the data; the agents only ever see schema, stats and samples.

Two tables live in each workspace:
  raw    - the file exactly as uploaded
  clean  - the result of the cleaning plan (created by the cleaner)
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

_ALLOWED_SQL = re.compile(r"^\s*(with|select)\b", re.IGNORECASE | re.DOTALL)
_FORBIDDEN_SQL = re.compile(
    r"\b(insert|update|delete|drop|alter|create|attach|detach|copy|export|import|install|load|"
    r"pragma|set|call|read_csv\w*|read_parquet|read_json\w*|read_text|read_blob|glob)\b",
    re.IGNORECASE,
)


class SQLError(ValueError):
    pass


class Workspace:
    """One uploaded dataset and everything derived from it."""

    def __init__(self, df: pd.DataFrame, name: str = "dataset"):
        self.name = name
        self.con = duckdb.connect(":memory:")
        self.con.register("_raw_df", df)
        self.con.execute("CREATE TABLE raw AS SELECT * FROM _raw_df")
        self.con.unregister("_raw_df")
        self.has_clean = False

    # ---------- loading ----------

    @classmethod
    def from_upload(cls, data: bytes, filename: str) -> "Workspace":
        suffix = Path(filename).suffix.lower()
        if suffix in (".xlsx", ".xls"):
            df = pd.read_excel(io.BytesIO(data))
        elif suffix == ".json":
            df = pd.read_json(io.BytesIO(data))
        elif suffix == ".parquet":
            df = pd.read_parquet(io.BytesIO(data))
        else:
            df = _read_csv_guess(data)
        df.columns = _unique_names([str(c) for c in df.columns])
        return cls(df, Path(filename).stem)

    @classmethod
    def from_path(cls, path: str | Path) -> "Workspace":
        p = Path(path)
        return cls.from_upload(p.read_bytes(), p.name)

    # ---------- reading ----------

    def df(self, table: str = "raw") -> pd.DataFrame:
        return self.con.execute(f'SELECT * FROM "{table}"').df()

    def active_table(self) -> str:
        return "clean" if self.has_clean else "raw"

    def set_clean(self, df: pd.DataFrame) -> None:
        self.con.register("_clean_df", df)
        self.con.execute("CREATE OR REPLACE TABLE clean AS SELECT * FROM _clean_df")
        self.con.unregister("_clean_df")
        self.has_clean = True

    def schema(self, table: str | None = None) -> list[dict[str, str]]:
        table = table or self.active_table()
        rows = self.con.execute(f'DESCRIBE "{table}"').fetchall()
        return [{"column": r[0], "type": r[1]} for r in rows]

    def row_count(self, table: str | None = None) -> int:
        table = table or self.active_table()
        return self.con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]

    def sample(self, n: int, table: str | None = None) -> list[dict[str, Any]]:
        if n <= 0:
            return []
        table = table or self.active_table()
        df = self.con.execute(f'SELECT * FROM "{table}" USING SAMPLE {int(n)} ROWS (reservoir, 42)').df()
        return _records(df)

    def column_stats(self, table: str | None = None) -> list[dict[str, Any]]:
        """Per-column facts that let an agent understand the data without reading every row."""
        df = self.df(table or self.active_table())
        stats = []
        for col in df.columns:
            s = df[col]
            info: dict[str, Any] = {
                "column": col,
                "dtype": str(s.dtype),
                "missing": int(s.isna().sum()),
                "missing_pct": round(float(s.isna().mean()) * 100, 1),
                "distinct": int(s.nunique(dropna=True)),
            }
            if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
                d = s.describe()
                info.update(
                    min=_py(d.get("min")), max=_py(d.get("max")),
                    mean=_py(round(d.get("mean"), 4)) if pd.notna(d.get("mean")) else None,
                )
            elif pd.api.types.is_datetime64_any_dtype(s):
                info.update(min=str(s.min()), max=str(s.max()))
            else:
                top = s.dropna().astype(str).value_counts().head(5)
                info["top_values"] = {str(k): int(v) for k, v in top.items()}
                lengths = s.dropna().astype(str).str.len()
                if len(lengths):
                    info["avg_length"] = round(float(lengths.mean()), 1)
            stats.append(info)
        return stats

    def duplicate_rows(self, table: str | None = None) -> int:
        df = self.df(table or self.active_table())
        return int(df.duplicated().sum())

    # ---------- SQL for agents ----------

    def query(self, sql: str, limit: int = 50) -> pd.DataFrame:
        """Run a read-only query written by an agent. Only SELECT/WITH on the workspace tables."""
        cleaned = sql.strip().rstrip(";").strip()
        if ";" in cleaned:
            raise SQLError("Only one statement is allowed.")
        if not _ALLOWED_SQL.match(cleaned):
            raise SQLError("Only SELECT queries are allowed.")
        if _FORBIDDEN_SQL.search(_strip_strings(cleaned)):
            raise SQLError("That query uses a statement or function that is not allowed.")
        cur = self.con.cursor()
        try:
            cur.execute("SET enable_external_access = false")
        except duckdb.Error:
            pass
        try:
            return cur.execute(f"SELECT * FROM ({cleaned}) AS q LIMIT {int(limit)}").df()
        except duckdb.Error as e:
            raise SQLError(str(e).split("\n")[0]) from e
        finally:
            cur.close()


# ---------- helpers ----------

def _read_csv_guess(data: bytes) -> pd.DataFrame:
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(io.BytesIO(data), sep=None, engine="python", encoding=encoding)
        except UnicodeDecodeError:
            continue
    return pd.read_csv(io.BytesIO(data), encoding_errors="replace")


def _unique_names(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in names:
        n = n.strip() or "column"
        if n in seen:
            seen[n] += 1
            n = f"{n}_{seen[n]}"
        else:
            seen[n] = 0
        out.append(n)
    return out


def _strip_strings(sql: str) -> str:
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def _py(v: Any) -> Any:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if hasattr(v, "item"):
        return v.item()
    return v


def _records(df: pd.DataFrame) -> list[dict[str, Any]]:
    out = []
    for row in df.to_dict(orient="records"):
        out.append({k: (None if _isna(v) else (str(v) if not isinstance(v, (int, float, bool, str)) else v))
                    for k, v in row.items()})
    return out


def _isna(v: Any) -> bool:
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def records(df: pd.DataFrame) -> list[dict[str, Any]]:
    return _records(df)
