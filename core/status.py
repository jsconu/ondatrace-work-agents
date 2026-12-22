"""What a record's status means. Every rule about statuses lives here.

Callers ask a question (is it live, is it decided) and never compare status
words themselves. A record is live until its status says it's finished, so a
status nobody recognizes can hide nothing: it still counts as live.

People's entries are checked against ALLOWED when they're saved. Records
already stored with another status are still read, and refresh asks the person
to pick a known one.
"""

from __future__ import annotations

# The first status is what a record gets when none is given.
ALLOWED = {
    "work_item": ("open", "backlog", "planned", "in_sprint", "in_progress", "active", "blocked", "waiting", "on_hold",
                  "done", "cancelled", "descoped"),
    "commitment": ("active", "done", "cancelled"),
    "followup": ("open", "waiting", "done", "cancelled"),
    "decision": ("requested", "approved", "awaiting_customer_confirmation", "rejected", "closed", "cancelled"),
    "proposal": ("proposed", "draft", "approved_internally", "rejected", "withdrawn", "closed"),
    "forecast": ("unconfirmed", "confirmed", "superseded"),
    "objective": ("active", "planned", "on_hold", "done", "retired", "cancelled"),
    "initiative": ("active", "planned", "on_hold", "done", "cancelled"),
    "risk": ("open", "resolved", "closed"),
    "conflict": ("open", "addressed", "resolved"),
    "observation": ("recorded", "open", "resolved"),
    "evidence": ("recorded", "verified"),
    "metric": ("unknown", "green", "amber", "red"),
    "note": ("recorded", "draft", "archived"),
}

FINISHED = {
    "done", "closed", "resolved", "cancelled", "superseded", "descoped", "retired", "archived",
    "approved", "approved_internally", "awaiting_customer_confirmation", "rejected", "declined", "withdrawn",
}
DECIDED = {"approved", "awaiting_customer_confirmation", "closed"}


def default(kind: str) -> str:
    return ALLOWED.get(kind, ("open",))[0]


def finished(kind: str) -> str | None:
    """The status "done" gives this kind of record, or None if it's never finished."""
    return next((s for s in ("done", "closed", "resolved", "archived") if s in ALLOWED.get(kind, ("done",))), None)


def clean(status) -> str:
    """'In progress' and 'in-progress' both mean in_progress."""
    return "_".join(str(status).strip().lower().replace("-", " ").split())


def problem(kind: str, status) -> str | None:
    """Why this status can't be saved, or None if it can."""
    allowed = ALLOWED.get(kind)
    if allowed is None or clean(status) in allowed:
        return None
    return f"\"{status}\" isn't a status a {kind} can have. Use one of: {', '.join(allowed)}"


def needs_fixing(record: dict) -> bool:
    """A stored status that means nothing here. "open" was the old default for every kind, so it's fine."""
    return record["status"] != "open" and problem(record["kind"], record["status"]) is not None


def is_live(record: dict) -> bool:
    return record["status"] not in FINISHED


def is_decided(record: dict) -> bool:
    return record["kind"] == "decision" and record["status"] in DECIDED


def is_promise(record: dict) -> bool:
    """Something one person told another they would do, whether it was saved as a commitment or a follow-up."""
    return record["kind"] == "commitment" or (record["kind"] == "followup" and record["basis"] == "promise")
