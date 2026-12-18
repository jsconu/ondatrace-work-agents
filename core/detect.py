"""Change detection and decision follow-through (issue 05).

Runs after every applied event and derives records nobody should have to write
by hand: a conflict when a promise depends on work that won't make it, a
customer follow-up when a decision is approved, and closure when the account
owner records the customer's answer.

Rules:
- A newer forecast never replaces a promise. Detectors flag the gap; only the
  commitment's owner changes the commitment.
- Detectors are idempotent. They write only when the derived record would
  actually change, so replaying anything produces no new records or alerts.
- Nothing here writes to an external system or sends a message. Alerts are
  entries in the person's own hub, addressed only to people who can read the
  record.
"""

from __future__ import annotations

from .access import audience_members, can_read
from .contracts import commit_record

SYSTEM = "system-change-detection"


def _of_kind(store, kind):
    return sorted((r for r in store.values() if r["kind"] == kind), key=lambda r: r["id"])


def _forecast_for(store, work_id):
    found = [r for r in _of_kind(store, "forecast") if work_id in r.get("about", [])]
    return found[-1] if found else None


def _covers(outer_audience, inner_audience, model):
    """True if everyone who can read outer can also read inner."""
    outer = audience_members(outer_audience, model) or set()
    inner = audience_members(inner_audience, model) or set()
    return outer <= inner


def _same(a, b):
    """Compare two records ignoring version, update day and supersedes."""
    skip = {"version", "updated_day", "supersedes"}
    return {k: v for k, v in a.items() if k not in skip} == {k: v for k, v in b.items() if k not in skip}


def _write(store, draft, day, model, alerts, notify):
    """Write draft if it changes anything. Returns the store."""
    current = store.get(draft["id"])
    if current is not None and _same(current, draft):
        return store
    record = dict(draft)
    record["version"] = 1 if current is None else current["version"] + 1
    record["updated_day"] = day
    if current is not None:
        record["supersedes"] = f"{draft['id']}@{current['version']}"
    store = commit_record(store, record, None if current is None else current["version"], model)
    for who in sorted(set(notify)):
        if can_read(who, record, model):
            alerts.append({"to": who, "record": record["id"], "version": record["version"], "status": record["status"], "day": day})
    return store


def _conflict_draft(store, commitment, model):
    """The conflict record a commitment should have right now, or None."""
    deadline = commitment.get("data", {}).get("full_delivery_day", commitment.get("due_day"))
    if deadline is None:
        return None, []
    for work_id in commitment.get("depends_on", []):
        work = store.get(work_id)
        if work is None or work["kind"] != "work_item":
            continue
        forecast = _forecast_for(store, work_id)
        confirmed = forecast is not None and forecast["status"] == "confirmed"
        if confirmed:
            delivery = forecast["data"].get("full_delivery_day")
            at_risk = delivery is not None and delivery > deadline
            summary = f"Commitment due day {deadline} will not hold as promised. Engineering confirms day {delivery}"
            question = f"Does the customer need full scope by day {deadline}, or would a smaller first release work?"
        else:
            delivery = work.get("data", {}).get("sprint_end_day")
            at_risk = delivery is not None and delivery > deadline
            summary = (f"Commitment due day {deadline} may not hold. Its dependency sits in a sprint "
                       f"ending day {delivery} with no confirmed date")
            question = (f"Has engineering confirmed an earliest feasible date, and does the customer "
                        f"need full scope by day {deadline}?")
        if not at_risk:
            continue
        about = [commitment["id"]]
        if forecast is not None and _covers(commitment["audience"], forecast["audience"], model):
            about.append(forecast["id"])
        draft = {
            "id": f"conflict-{commitment['id']}",
            "kind": "conflict",
            "summary": summary,
            "basis": "inference",
            "owner": commitment["owner"],
            "audience": commitment["audience"],
            "status": "open",
            "about": about,
            "data": {"question": question, "evidence_quality": "high" if confirmed else "low"},
        }
        notify = [commitment["owner"], work["owner"]] + ([forecast["owner"]] if forecast else [])
        return draft, notify
    return None, []


def _addressing_decision(store, commitment_id):
    for decision in _of_kind(store, "decision"):
        if commitment_id in decision.get("depends_on", []) and decision["status"] == "awaiting_customer_confirmation":
            return decision
    return None


def detect(store, day, model):
    """Run every detector once. Returns (store, alerts)."""
    alerts = []

    for commitment in _of_kind(store, "commitment"):
        if commitment["status"] != "active":
            continue
        conflict_id = f"conflict-{commitment['id']}"
        draft, notify = _conflict_draft(store, commitment, model)
        existing = store.get(conflict_id)
        if draft is not None:
            decision = _addressing_decision(store, commitment["id"])
            if decision is not None:
                draft["status"] = "addressed"
                draft["data"]["addressed_by"] = decision["id"]
                notify = [commitment["owner"]]
            store = _write(store, draft, day, model, alerts, notify)
        elif existing is not None and existing["status"] != "resolved":
            resolved = dict(existing)
            resolved["status"] = "resolved"
            resolved["summary"] = f"Commitment due day {commitment.get('data', {}).get('full_delivery_day', commitment.get('due_day'))} is covered by the current forecast"
            store = _write(store, resolved, day, model, alerts, [commitment["owner"]])

    for decision in _of_kind(store, "decision"):
        for commitment_id in decision.get("depends_on", []):
            commitment = store.get(commitment_id)
            if commitment is None or commitment["kind"] != "commitment":
                continue
            followup_id = f"followup-{decision['id']}"
            answered = decision["id"] in commitment.get("evidence", []) and commitment.get("data", {}).get("customer_response")
            if decision["status"] == "awaiting_customer_confirmation" and followup_id not in store:
                store = _write(store, {
                    "id": followup_id,
                    "kind": "followup",
                    "summary": f"Confirm with the customer before the promise changes: {decision['summary']}",
                    "basis": "decision",
                    "owner": commitment["owner"],
                    "audience": decision["audience"],
                    "status": "open",
                    "due_day": decision["data"].get("approved_day", day) + 1,
                    "depends_on": [decision["id"]],
                }, day, model, alerts, [commitment["owner"]])
            if answered and followup_id in store and store[followup_id]["status"] != "done":
                done = dict(store[followup_id])
                done["status"] = "done"
                store = _write(store, done, day, model, alerts, [done["owner"], decision.get("data", {}).get("requested_by", done["owner"])])
            if answered and decision["status"] == "awaiting_customer_confirmation":
                closed = dict(store[decision["id"]])
                closed["status"] = "closed"
                closed["data"] = dict(closed["data"], customer_response=commitment["data"]["customer_response"])
                store = _write(store, closed, day, model, alerts, [closed["owner"], closed["data"].get("requested_by", closed["owner"])])
    return store, alerts
