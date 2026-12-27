from arkit import schema
from arkit.schema import validate

REPLY = {"type": "object", "required": ["summary", "ok"], "properties": {
    "summary": {"type": "string", "description": "what you did"},
    "ok": {"type": "boolean"},
    "n": {"type": "integer", "minimum": 0},
    "score": {"type": ["number", "null"]},
    "level": {"type": "string", "enum": ["large", "small"]},
    "items": {"type": "array", "items": {"type": "object", "required": ["id"],
                                         "properties": {"id": {"type": "string"}}}}}}


def test_valid():
    assert validate({"summary": "s", "ok": True, "n": 3, "score": None, "level": "small",
                     "items": [{"id": "a"}, {"id": "b", "extra": 1}]}, REPLY) == []
    assert validate({"summary": "s", "ok": False, "score": 1.5, "n": 2.0}, REPLY) == []
    assert validate(anything := [1, "x"], None) == [] and validate(anything, {}) == []


def test_required_and_types():
    p = validate({"ok": "yes", "n": True, "score": "high"}, REPLY)
    assert any("missing required field 'summary'" in x for x in p)
    assert any("$.ok: expected boolean, got string" in x for x in p)
    assert any("$.n: expected integer, got boolean" in x for x in p)      # a bool is not an integer
    assert any("$.score: expected number or null" in x for x in p)
    assert validate([], REPLY) == ["$: expected object, got array"]
    assert validate(1.5, {"type": "integer"}) and validate(float("nan"), {"type": "number"})
    assert validate(None, {"type": "string"}) and validate(None, {"type": ["string", "null"]}) == []


def test_nested_enum_items_bounds():
    p = validate({"summary": "s", "ok": True, "level": "huge", "n": -1, "items": [{"id": 1}, {}, "x"]}, REPLY)
    assert any("$.level" in x and "not one of" in x for x in p)
    assert any("$.n" in x and "minimum" in x for x in p)
    assert any(x.startswith("$.items[0].id: expected string") for x in p)
    assert any("$.items[1]: missing required field 'id'" in x for x in p)
    assert any(x.startswith("$.items[2]: expected object") for x in p)
    s = {"type": "array", "minItems": 1, "maxItems": 2, "items": {"type": "string", "minLength": 2}}
    assert validate([], s) and validate(["ab", "cd", "ef"], s) and validate(["a"], s) and validate(["ab"], s) == []


def test_additional_properties():
    s = {"type": "object", "properties": {"a": {"type": "integer"}}, "additionalProperties": False}
    assert validate({"a": 1, "b": 2}, s) == ["$: unexpected field 'b'"]
    s["additionalProperties"] = {"type": "string"}
    assert validate({"a": 1, "b": "x"}, s) == [] and validate({"a": 1, "b": 2}, s)


def test_check_schema_and_describe():
    assert schema.check_schema(REPLY) == []
    bad = schema.check_schema({"type": "objekt", "properties": {"a": {"type": ["string", "nul"]}}, "required": "a"})
    assert len(bad) == 3
    d = schema.describe(REPLY)
    assert "- summary (string): what you did" in d and "- n (integer, optional)" in d
    assert "one of 'large', 'small'" in d and "- score (number or null, optional)" in d
