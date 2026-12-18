"""Apply scenario events to baseline records, running change detection after each.

An event whose dedupe_key was already applied is skipped, so delivering the
same source revision twice creates no new records and no new alerts.
"""

from __future__ import annotations

from .pipeline import apply


def replay(baseline_records: list, events: list, model: dict, through_event=None, detection=True):
    """Apply events in order. Returns (store, log).

    Each log row: {"event", "applied", "created", "alerts"}. created counts
    records that did not exist before the event, including derived ones.
    """
    store = {r["id"]: r for r in baseline_records}
    seen = set()
    log = []
    for event in events:
        if event.get("dedupe_key") in seen:
            log.append({"event": event["id"], "applied": False, "created": 0, "alerts": []})
        else:
            writes = [(u["record"], u["expected_version"]) for u in event["upserts"]]
            store, created, alerts = apply(store, writes, event["day"], model, detection=detection)
            if event.get("dedupe_key"):
                seen.add(event["dedupe_key"])
            log.append({"event": event["id"], "applied": True, "created": len(created), "alerts": alerts})
        if event["id"] == through_event:
            break
    return store, log
