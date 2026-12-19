"""Bring a model's JSON reply into the shape the agents expect.

Claude's structured outputs already guarantee the schema; free models do not, so their
replies can miss fields, add extra ones, or use values outside an enum. This fills
missing fields with null, drops unknown ones and nulls out invalid enum values, so the
agents can then skip anything still unusable instead of crashing.
"""

from __future__ import annotations

from typing import Any


def _allowed_types(schema: dict[str, Any]) -> list[dict[str, Any]]:
    if "anyOf" in schema:
        return [s for s in schema["anyOf"] if s.get("type") != "null"]
    return [schema]


def repair(value: Any, schema: dict[str, Any]) -> Any:
    nullable = "anyOf" in schema and any(s.get("type") == "null" for s in schema["anyOf"])
    options = _allowed_types(schema)
    if value is None:
        return None
    for opt in options:
        t = opt.get("type")
        if t == "object" and isinstance(value, dict):
            props = opt.get("properties", {})
            return {k: repair(value.get(k), s) for k, s in props.items()}
        if t == "array" and isinstance(value, list):
            item = opt.get("items", {})
            return [repair(v, item) for v in value]
        if t == "string" and not isinstance(value, (dict, list)):
            s = str(value)
            if "enum" in opt and s not in opt["enum"]:
                lowered = {e.lower(): e for e in opt["enum"]}
                s = lowered.get(s.lower().strip())
                if s is None:
                    continue
            return s
        if t == "integer":
            try:
                return int(float(value))
            except (TypeError, ValueError):
                continue
        if t == "number":
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
        if t == "boolean":
            if isinstance(value, bool):
                return value
            if str(value).lower() in ("true", "false", "yes", "no"):
                return str(value).lower() in ("true", "yes")
            continue
    if nullable:
        return None
    t = options[0].get("type") if options else None
    return {"array": [], "object": {}, "string": None}.get(t)
