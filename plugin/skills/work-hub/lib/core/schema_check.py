"""A small JSON Schema checker using only the standard library.

The skill runs in places where installing packages can fail, so this checks
the subset of JSON Schema the repository's own schemas use: type, required,
properties, additionalProperties (false), enum, const, pattern, minLength,
maxLength, minimum, items, minItems, maxItems, uniqueItems, $ref (to another
schema file by $id or by file name, and to #/$defs/...), and if/then. Other
keywords, such as format and description, are ignored. A test checks that it
agrees with the full jsonschema library on the repository's fixtures whenever
that library happens to be installed.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"

TYPES = {
    "object": dict, "array": list, "string": str, "boolean": bool, "null": type(None),
    "integer": int, "number": (int, float),
}


class SchemaIssue:
    def __init__(self, path, message):
        self.path, self.message = list(path), message


@lru_cache(maxsize=None)
def _schemas():
    by_ref = {}
    for path in SCHEMA_DIR.glob("*.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        by_ref[path.name] = doc
        if "$id" in doc:
            by_ref[doc["$id"]] = doc
    return by_ref


def load(name):
    return _schemas()[name]


def _is_type(value, expected):
    if isinstance(value, bool) and expected in ("integer", "number"):
        return False
    return isinstance(value, TYPES[expected])


def _resolve(ref, root):
    target, _, pointer = ref.partition("#")
    doc = _schemas()[target.rsplit("/", 1)[-1]] if target else root
    if target and target not in _schemas():
        doc = _schemas()[target.rsplit("/", 1)[-1]]
    node = doc
    for part in [p for p in pointer.split("/") if p]:
        node = node[part]
    return node, doc


def issues(value, schema, root=None, path=()):
    """Yield every SchemaIssue for value against schema."""
    root = root or schema
    if "$ref" in schema:
        node, doc = _resolve(schema["$ref"], root)
        yield from issues(value, node, doc, path)
        return
    expected = schema.get("type")
    if expected is not None:
        options = expected if isinstance(expected, list) else [expected]
        if not any(_is_type(value, t) for t in options):
            yield SchemaIssue(path, f"{value!r} is not of type {', '.join(options)}")
            return
    if "enum" in schema and value not in schema["enum"]:
        yield SchemaIssue(path, f"{value!r} is not one of {schema['enum']}")
    if "const" in schema and value != schema["const"]:
        yield SchemaIssue(path, f"{value!r} was expected to be {schema['const']!r}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            yield SchemaIssue(path, f"{value!r} is too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            yield SchemaIssue(path, f"{value!r} is too long")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            yield SchemaIssue(path, f"{value!r} does not match {schema['pattern']!r}")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and "minimum" in schema \
            and value < schema["minimum"]:
        yield SchemaIssue(path, f"{value!r} is less than the minimum of {schema['minimum']}")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            yield SchemaIssue(path, f"{value!r} should be non-empty" if schema["minItems"] == 1 else "too few items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            yield SchemaIssue(path, f"{value!r} has too many items")
        if schema.get("uniqueItems"):
            seen = [json.dumps(v, sort_keys=True) for v in value]
            if len(seen) != len(set(seen)):
                yield SchemaIssue(path, f"{value!r} has non-unique elements")
        if "items" in schema:
            for i, item in enumerate(value):
                yield from issues(item, schema["items"], root, (*path, i))
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                yield SchemaIssue(path, f"{key!r} is a required property")
        props = schema.get("properties", {})
        for key, item in value.items():
            if key in props:
                yield from issues(item, props[key], root, (*path, key))
            elif schema.get("additionalProperties") is False:
                yield SchemaIssue(path, f"Additional properties are not allowed ({key!r} was unexpected)")
            elif isinstance(schema.get("additionalProperties"), dict):
                yield from issues(item, schema["additionalProperties"], root, (*path, key))
    if "if" in schema and not list(issues(value, schema["if"], root, path)) and "then" in schema:
        yield from issues(value, schema["then"], root, path)
