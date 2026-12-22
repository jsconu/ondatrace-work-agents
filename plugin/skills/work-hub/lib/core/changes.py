"""What changed since an earlier look, in words a person can check.

A snapshot keeps the details people care about for every record they could
see. Comparing two snapshots gives the old and new values, so a change made
minutes after a refresh is still caught, and nothing depends on dates.
"""

from __future__ import annotations

import hashlib
import json

BOOKKEEPING = {"version", "supersedes", "updated_day", "updated_date", "source"}


def _details(record: dict) -> dict:
    data = record.get("data", {})
    return {
        "summary": record["summary"],
        "status": record["status"],
        "due": record.get("due_date", record.get("due_day")),
        "finish": data.get("full_delivery_date", data.get("sprint_end_date", data.get("full_delivery_day"))),
        "waiting_on": data.get("waiting_on"),
        "owner": record["owner"],
    }


def snapshot(records) -> dict:
    """{record id: the details to compare next time}."""
    out = {}
    for record in records:
        content = json.dumps({k: v for k, v in record.items() if k not in BOOKKEEPING}, sort_keys=True)
        out[record["id"]] = {**_details(record), "content": hashlib.sha256(content.encode()).hexdigest()[:16]}
    return out


LABELS = {"due": "Due date", "finish": "Finish date", "status": "Status", "waiting_on": "Waiting on", "owner": "Owner"}


def _say(value) -> str:
    return "none" if value is None else str(value).replace("_", " ")


def describe_change(old: dict | None, new: dict) -> str | None:
    """'Due date moved from 2027-05-10 to 2027-05-20.', 'New.', or None if nothing changed."""
    if old is None:
        return "New."
    if old == new:
        return None
    parts = []
    for key, label in LABELS.items():
        if old.get(key) != new.get(key):
            verb = "moved" if key in ("due", "finish") and None not in (old.get(key), new.get(key)) else "changed"
            parts.append(f"{label} {verb} from {_say(old.get(key))} to {_say(new.get(key))}.")
    if old.get("summary") != new.get("summary"):
        parts.append(f"It used to say \"{old.get('summary')}\".")
    return " ".join(parts) or "Details updated."


def compare(before: dict | None, now: dict) -> dict:
    """{record id: what changed}. With nothing to compare to, nothing counts as changed."""
    if before is None:
        return {}
    found = {rid: describe_change(before.get(rid), details) for rid, details in now.items()}
    return {rid: text for rid, text in found.items() if text}
