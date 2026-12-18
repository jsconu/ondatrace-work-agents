"""Who can read what.

Access comes from authenticated membership and explicit grants. A title never
unlocks anything. Every function here filters before it counts, searches or
returns anything, so an unauthorized identity learns nothing, not even a count.
"""

from __future__ import annotations

PERSONAL_PREFIX = "personal:"


def build_model(identities_doc: dict) -> dict:
    """Turn the identities fixture into {"identities": {id: row}, "groups": {id: set}}."""
    return {
        "identities": {row["id"]: row for row in identities_doc["identities"]},
        "groups": {g["id"]: set(g["members"]) for g in identities_doc["groups"]},
    }


def audience_members(audience: str, model: dict) -> set | None:
    """Members who can read an audience, or None if the audience does not exist."""
    if audience.startswith(PERSONAL_PREFIX):
        who = audience[len(PERSONAL_PREFIX):]
        return {who} if who in model["identities"] else None
    return model["groups"].get(audience)


def covers(outer_audience: str, inner_audience: str, model: dict) -> bool:
    """True if everyone who can read outer can also read inner.

    Fails closed: an audience that doesn't resolve covers nothing and is
    covered by nothing.
    """
    outer = audience_members(outer_audience, model)
    inner = audience_members(inner_audience, model)
    return outer is not None and inner is not None and outer <= inner


def can_read(identity_id: str, record: dict, model: dict) -> bool:
    members = audience_members(record["audience"], model)
    return members is not None and identity_id in members


def visible_records(identity_id: str, records, model: dict) -> list:
    """Records this identity may read, sorted by id."""
    items = records.values() if isinstance(records, dict) else records
    return sorted((r for r in items if can_read(identity_id, r, model)), key=lambda r: r["id"])


def search(identity_id: str, records, model: dict, term: str) -> list:
    """Case-insensitive text search. Access is applied first, then the match."""
    needle = term.lower()
    hits = []
    for record in visible_records(identity_id, records, model):
        haystack = " ".join(
            [record["id"], record["summary"], str(record.get("data", ""))]
        ).lower()
        if needle in haystack:
            hits.append(record)
    return hits


def counts(identity_id: str, records, model: dict) -> dict:
    """Counts over visible records only."""
    visible = visible_records(identity_id, records, model)
    return {
        "records": len(visible),
        "conflicts": sum(1 for r in visible if r["kind"] == "conflict"),
        "decisions": sum(1 for r in visible if r["kind"] == "decision"),
    }
