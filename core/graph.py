"""Relationships between records, and safe traversal over them.

Records link to each other through depends_on, supports, about and evidence.
Everything here works on a store dict ({id: record}) and never invents a link.

The most important helper is shared_subset: before reasoning on behalf of an
audience, cut the store down to what every member of that audience can read.
Anything derived from that subset can be shown to all of them without leaking
what some of them can't see.
"""

from __future__ import annotations

from .access import covers

LINKS = ("depends_on", "supports", "about", "evidence")
APPROVED_DECISION = {"approved", "awaiting_customer_confirmation", "closed"}


def shared_subset(store: dict, audience: str, model: dict) -> dict:
    """Records every member of the audience can read."""
    return {rid: r for rid, r in store.items() if covers(audience, r["audience"], model)}


def reachable(store: dict, record_id: str, fields=("depends_on", "supports", "about")) -> set:
    """Every record reachable by following links forward. Excludes the start. Safe on cycles."""
    seen, stack = set(), [record_id]
    while stack:
        current = store.get(stack.pop())
        if current is None:
            continue
        for field in fields:
            for ref in current.get(field, []):
                if ref not in seen and ref in store:
                    seen.add(ref)
                    stack.append(ref)
    seen.discard(record_id)
    return seen


def depends_closure(store: dict, record_id: str) -> set:
    """Everything a record depends on, at any depth."""
    return reachable(store, record_id, ("depends_on",))


def dependency_chain(store: dict, record_id: str) -> list:
    """Work items a record depends on at any depth, nearest first.

    Follows depends_on through any kind of record, so a promise that depends
    on another promise still reaches the work underneath it.
    """
    order, seen, queue = [], {record_id}, [record_id]
    while queue:
        current = store.get(queue.pop(0))
        if current is None:
            continue
        for ref in current.get("depends_on", []):
            target = store.get(ref)
            if ref in seen or target is None:
                continue
            seen.add(ref)
            queue.append(ref)
            if target["kind"] == "work_item":
                order.append(ref)
    return order


def latest_forecast(store: dict, work_id: str):
    """The newest forecast about a work item. Newer replaces older; nothing replaces a promise."""
    found = [r for r in store.values()
             if r["kind"] == "forecast" and work_id in r.get("about", []) and r["status"] != "superseded"]
    if not found:
        return None
    return max(found, key=lambda r: (r.get("updated_day", -1), r.get("updated_date", ""), r["version"], r["id"]))


def approved_proposals(store: dict) -> dict:
    """Proposal id -> the decision that approved it (or None if marked approved directly)."""
    out = {}
    for record in store.values():
        if record["kind"] == "proposal" and record["status"] == "approved_internally":
            out.setdefault(record["id"], None)
        if record["kind"] == "decision" and record["status"] in APPROVED_DECISION \
                and record.get("data", {}).get("approved_option"):
            for ref in record.get("evidence", []):
                target = store.get(ref)
                if target is not None and target["kind"] == "proposal":
                    out[ref] = record["id"]
    return out
