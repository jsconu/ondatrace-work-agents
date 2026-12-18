"""Shared contracts and validation (issue 02).

Rejects unknown module types, missing audiences, invalid references and stale
writes. Nothing here reads a live system. It only checks structure and access.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from .access import audience_members, covers

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_DIR = ROOT / "schemas"
REF_FIELDS = ("depends_on", "supports", "evidence", "about")


class ContractError(ValueError):
    """A record, layout or write breaks a contract."""


class StaleWriteError(ContractError):
    """A write was based on a version that is no longer current."""


@lru_cache(maxsize=None)
def _registry() -> Registry:
    registry = Registry()
    for path in SCHEMA_DIR.glob("*.json"):
        contents = json.loads(path.read_text())
        registry = registry.with_resource(contents["$id"], Resource.from_contents(contents))
    return registry


def schema_validator(name: str) -> Draft202012Validator:
    schema = json.loads((SCHEMA_DIR / name).read_text())
    return Draft202012Validator(schema, registry=_registry())


def check_schema(name: str, document: dict, label: str = "document") -> None:
    errors = sorted(schema_validator(name).iter_errors(document), key=lambda e: list(e.path))
    if errors:
        first = errors[0]
        where = "/".join(str(p) for p in first.path) or "(root)"
        raise ContractError(f"{label} breaks {name} at {where}: {first.message}")


def validate_record(record: dict, model: dict) -> None:
    """Schema, a real audience and a known owner."""
    label = f"record {record.get('id', '?')}"
    if not record.get("audience"):
        raise ContractError(f"{label} has no audience")
    check_schema("record.schema.json", record, label)
    if audience_members(record["audience"], model) is None:
        raise ContractError(f"{label} names an unknown audience: {record['audience']}")
    if record["owner"] not in model["identities"]:
        raise ContractError(f"{label} names an unknown owner: {record['owner']}")


def validate_record_set(records, model: dict) -> None:
    """Validate every record, then check references.

    A reference must resolve. It must also stay inside the referencing record's
    audience: if everyone who can read the record cannot read its target, the
    reference would reveal that the target exists.
    """
    items = list(records.values()) if isinstance(records, dict) else list(records)
    by_id = {}
    for record in items:
        if record["id"] in by_id:
            raise ContractError(f"duplicate record id: {record['id']}")
        by_id[record["id"]] = record
    for record in items:
        validate_record(record, model)
    for record in items:
        for field in REF_FIELDS:
            for ref in record.get(field, []):
                target = by_id.get(ref)
                if target is None:
                    raise ContractError(f"record {record['id']} {field} points at missing record {ref}")
                if not covers(record["audience"], target["audience"], model):
                    raise ContractError(
                        f"record {record['id']} {field} points at {ref}, "
                        f"which some of its readers cannot see"
                    )


def validate_layout(module_names: list, registry: dict) -> None:
    """A hub layout may use only registered module types, and must include the required ones."""
    known = registry["modules"]
    for name in module_names:
        if name not in known:
            raise ContractError(f"unknown module type: {name}")
    for name in registry["required_in_every_hub"]:
        if name not in module_names:
            raise ContractError(f"layout is missing required module: {name}")


def commit_record(store: dict, record: dict, expected_version, model: dict) -> dict:
    """Write one record with a version check. Returns the updated store.

    A new record needs expected_version None and version 1. An update needs the
    expected version to match the stored one and the new version to be one higher.
    On a conflict the caller reloads and asks for reconciliation.
    """
    validate_record(record, model)
    current = store.get(record["id"])
    if current is None:
        if expected_version is not None or record["version"] != 1:
            raise StaleWriteError(f"{record['id']} does not exist yet, so the write must be version 1")
    else:
        if expected_version != current["version"]:
            raise StaleWriteError(
                f"{record['id']} is at version {current['version']}, write expected {expected_version}"
            )
        if record["version"] != current["version"] + 1:
            raise ContractError(f"{record['id']} must move to version {current['version'] + 1}")
    updated = dict(store)
    updated[record["id"]] = record
    return updated


VERSION_FIELDS = ("version", "supersedes")


def next_version(record_id: str, current_version):
    """(new version, supersedes reference) for a write on top of current_version."""
    if current_version is None:
        return 1, None
    return current_version + 1, f"{record_id}@{current_version}"


def write_record(store: dict, draft: dict, model: dict, base_version="current", stamp=None):
    """Write a record, working out its version. Returns (store, written record or None).

    - A draft identical to the stored record (ignoring version bookkeeping and
      the `stamp` fields) is a no-op and returns None.
    - base_version is the version the caller last saw. "current" means "on top
      of whatever is stored", for writers that just read the store, such as
      detection. Anything else is checked first, so a stale write is refused
      even when its content happens to match.
    - stamp: fields to set on a real write only, such as updated_day.
    """
    stamp = stamp or {}
    current = store.get(draft["id"])
    record = {k: v for k, v in draft.items() if k not in VERSION_FIELDS}
    expected = None if current is None else current["version"]
    # A writer working from an old version is refused even if it happens to match,
    # because it decided without seeing what changed.
    if base_version != "current" and base_version != expected:
        raise StaleWriteError(f"{draft['id']} is at version {expected}, write expected {base_version}")
    if current is not None:
        ignore = set(VERSION_FIELDS) | set(stamp)
        if {k: v for k, v in current.items() if k not in ignore} == {k: v for k, v in record.items() if k not in ignore}:
            return store, None
    record.update(stamp)
    record["version"], supersedes = next_version(draft["id"], expected)
    if supersedes:
        record["supersedes"] = supersedes
    store = commit_record(store, record, expected, model)
    return store, record

