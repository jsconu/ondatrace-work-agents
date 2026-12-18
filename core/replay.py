"""Replay scenario events against baseline records.

This applies fixtures so tests and the validator can check expected results. It
is not change detection. Issue 05 adds that.
"""

from __future__ import annotations

from .contracts import commit_record


def replay(baseline_records: list, events: list, model: dict, through_event=None):
    """Apply events in order. Returns (store, log).

    An event whose dedupe_key was already applied is skipped, so delivering the
    same source revision twice creates nothing new. Stops after through_event.
    """
    store = {r["id"]: r for r in baseline_records}
    seen = set()
    log = []
    for event in events:
        if event.get("dedupe_key") in seen:
            log.append({"event": event["id"], "applied": False, "created": 0})
        else:
            created = 0
            for upsert in event["upserts"]:
                if upsert["record"]["id"] not in store:
                    created += 1
                store = commit_record(store, upsert["record"], upsert["expected_version"], model)
            if event.get("dedupe_key"):
                seen.add(event["dedupe_key"])
            log.append({"event": event["id"], "applied": True, "created": created})
        if event["id"] == through_event:
            break
    return store, log
