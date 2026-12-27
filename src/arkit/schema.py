"""A small JSON-Schema validator (standard library only).

Supported keywords: type (a name or a list of names, so ["string", "null"] makes a field nullable), properties,
required, additionalProperties (false, or a schema), items, enum, const, minItems, maxItems, minLength, maxLength,
minimum, maximum. Anything else in a schema ("description", "title", ...) is ignored.

    problems = validate(obj, schema)      # [] means valid; each problem names the path of the offending value
"""
from __future__ import annotations

from typing import Any

TYPES = ("object", "array", "string", "integer", "number", "boolean", "null")


def _is(value: Any, t: str) -> bool:
    if t == "object":
        return isinstance(value, dict)
    if t == "array":
        return isinstance(value, (list, tuple))
    if t == "string":
        return isinstance(value, str)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "null":
        return value is None
    if isinstance(value, bool):  # bool is an int in Python but not a number in JSON
        return False
    if t == "integer":
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    if t == "number":
        return isinstance(value, (int, float)) and value == value  # NaN is not JSON
    raise ValueError(f"unknown type {t!r} in schema")


def _name(value: Any) -> str:
    for t in ("null", "boolean", "integer", "number", "string", "array", "object"):
        if _is(value, t):
            return t
    return type(value).__name__


def validate(value: Any, schema: dict | None, path: str = "$") -> list[str]:
    """Problems of `value` against `schema`; empty list = valid."""
    if not schema:
        return []
    out: list[str] = []
    t = schema.get("type")
    if t is not None:
        types = [t] if isinstance(t, str) else list(t)
        if not any(_is(value, x) for x in types):
            return [f"{path}: expected {' or '.join(types)}, got {_name(value)}"]
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{path}: {value!r} is not one of {schema['enum']!r}")
    if "const" in schema and value != schema["const"]:
        out.append(f"{path}: must be {schema['const']!r}")
    if isinstance(value, dict):
        props = schema.get("properties") or {}
        for k in schema.get("required") or []:
            if k not in value:
                out.append(f"{path}: missing required field {k!r}")
        for k, v in value.items():
            if k in props:
                out += validate(v, props[k], f"{path}.{k}")
            else:
                extra = schema.get("additionalProperties", True)
                if extra is False:
                    out.append(f"{path}: unexpected field {k!r}")
                elif isinstance(extra, dict):
                    out += validate(v, extra, f"{path}.{k}")
    elif isinstance(value, (list, tuple)):
        if "minItems" in schema and len(value) < schema["minItems"]:
            out.append(f"{path}: needs at least {schema['minItems']} items, has {len(value)}")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            out.append(f"{path}: allows at most {schema['maxItems']} items, has {len(value)}")
        if isinstance(schema.get("items"), dict):
            for i, v in enumerate(value):
                out += validate(v, schema["items"], f"{path}[{i}]")
    elif isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            out.append(f"{path}: shorter than {schema['minLength']} characters")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            out.append(f"{path}: longer than {schema['maxLength']} characters")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            out.append(f"{path}: {value} is below the minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            out.append(f"{path}: {value} is above the maximum {schema['maximum']}")
    return out


def check_schema(schema: Any, path: str = "$") -> list[str]:
    """Problems of the schema itself (unknown type names, wrong shapes), so a typo is found before an agent runs."""
    if not isinstance(schema, dict):
        return [f"{path}: a schema must be an object"]
    out: list[str] = []
    t = schema.get("type")
    for x in ([] if t is None else [t] if isinstance(t, str) else list(t) if isinstance(t, list) else [None]):
        if x not in TYPES:
            out.append(f"{path}: unknown type {x!r}")
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        out.append(f"{path}: properties must be an object")
        props = {}
    for k, v in props.items():
        out += check_schema(v, f"{path}.{k}")
    req = schema.get("required", [])
    if not isinstance(req, list) or not all(isinstance(k, str) for k in req):
        out.append(f"{path}: required must be a list of field names")
    if "items" in schema:
        out += check_schema(schema["items"], f"{path}[]")
    if "enum" in schema and not isinstance(schema["enum"], list):
        out.append(f"{path}: enum must be a list")
    if isinstance(schema.get("additionalProperties"), dict):
        out += check_schema(schema["additionalProperties"], f"{path}.*")
    return out


def describe(schema: dict) -> str:
    """One line per top-level field, for the reply protocol appended to an agent prompt."""
    req = set(schema.get("required") or [])
    lines = []
    for k, v in (schema.get("properties") or {}).items():
        t = v.get("type", "any")
        t = t if isinstance(t, str) else " or ".join(t)
        if "enum" in v:
            t += ", one of " + ", ".join(repr(x) for x in v["enum"])
        d = f": {v['description']}" if v.get("description") else ""
        lines.append(f"- {k} ({t}{'' if k in req else ', optional'}){d}")
    return "\n".join(lines)
