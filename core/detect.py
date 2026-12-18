"""Change detection and decision follow-through.

Runs after every applied event and derives records nobody should have to write
by hand: a conflict when a promise depends on work that won't make it, a
customer follow-up for each commitment an approved decision touches, and
closure once the customer's answer is recorded.

Rules:
- Reason only over what every reader of the result can see. Each conflict is
  computed from shared_subset(store, commitment audience), so a private
  forecast can't shape a shared summary, its numbers or its alerts.
- Follow dependencies through any number of steps, and report every blocker,
  not just the first.
- A newer forecast replaces an older one. Nothing replaces a promise: only the
  commitment's owner changes the commitment.
- Idempotent: write only when a derived record would actually change.
- Nothing here writes to an external system or sends a message. Alerts are
  hub entries, addressed only to people who can read the record.
"""

from __future__ import annotations

from .access import can_read
from .contracts import commit_record
from .graph import dependency_chain, latest_forecast, shared_subset


def _of_kind(store, kind):
    return sorted((r for r in store.values() if r["kind"] == kind), key=lambda r: r["id"])


def _same(a, b):
    skip = {"version", "updated_day", "supersedes"}
    return {k: v for k, v in a.items() if k not in skip} == {k: v for k, v in b.items() if k not in skip}


def _write(store, draft, day, model, alerts, notify):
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
            alerts.append({"to": who, "record": record["id"], "version": record["version"],
                           "status": record["status"], "day": day})
    return store


def _deadline(commitment):
    """Day number or ISO date the promise must hold by."""
    data = commitment.get("data", {})
    for value in (data.get("full_delivery_day"), commitment.get("due_day"),
                  data.get("full_delivery_date"), commitment.get("due_date")):
        if value is not None:
            return value
    return None


def _delivery(work, forecast, like):
    """When work lands, in the same unit as the deadline (day number or date)."""
    if forecast is not None and forecast["status"] == "confirmed":
        data, confirmed = forecast.get("data", {}), True
        keys = ("full_delivery_day",) if isinstance(like, int) else ("full_delivery_date",)
    else:
        data, confirmed = work.get("data", {}), False
        keys = ("sprint_end_day",) if isinstance(like, int) else ("sprint_end_date", "due_date")
    for key in keys:
        value = data.get(key, work.get(key) if not confirmed else None)
        if value is not None and type(value) is type(like):
            return value, confirmed
    return None, confirmed


def _blockers(shared, commitment):
    """Every work item, at any depth, that lands after the commitment's deadline."""
    deadline = _deadline(commitment)
    if deadline is None:
        return []
    found = []
    for work_id in dependency_chain(shared, commitment["id"]):
        work = shared[work_id]
        forecast = latest_forecast(shared, work_id)
        delivery, confirmed = _delivery(work, forecast, deadline)
        if delivery is not None and delivery > deadline:
            found.append({"work": work, "forecast": forecast, "delivery": delivery, "confirmed": confirmed})
    return found


def _conflict_draft(store, commitment, model):
    shared = shared_subset(store, commitment["audience"], model)
    blockers = _blockers(shared, commitment)
    if not blockers:
        return None, []
    deadline = _deadline(commitment)
    worst = max(blockers, key=lambda b: (b["delivery"], b["work"]["id"]))
    when = (lambda v: f"day {v}") if isinstance(deadline, int) else (lambda v: v)
    if worst["confirmed"]:
        summary = f"Commitment due {when(deadline)} will not hold as promised. Engineering confirms {when(worst['delivery'])}"
        question = f"Does the customer need full scope by {when(deadline)}, or would a smaller first release work?"
    else:
        summary = (f"Commitment due {when(deadline)} may not hold. Its dependency is planned to finish "
                   f"{when(worst['delivery'])} with no confirmed date") if not isinstance(deadline, int) else (
                   f"Commitment due day {deadline} may not hold. Its dependency sits in a sprint "
                   f"ending day {worst['delivery']} with no confirmed date")
        question = (f"Has engineering confirmed an earliest feasible date, and does the customer "
                    f"need full scope by {when(deadline)}?")
    if len(blockers) > 1:
        summary += f". {len(blockers)} pieces of work are late"
    about = [commitment["id"]] + sorted({b["forecast"]["id"] for b in blockers if b["forecast"]})
    draft = {
        "id": f"conflict-{commitment['id']}",
        "kind": "conflict",
        "summary": summary,
        "basis": "inference",
        "owner": commitment["owner"],
        "audience": commitment["audience"],
        "status": "open",
        "about": about,
        "data": {
            "question": question,
            "evidence_quality": "high" if worst["confirmed"] else "low",
            "blocking": sorted(b["work"]["id"] for b in blockers),
        },
    }
    notify = [commitment["owner"]] + [b["work"]["owner"] for b in blockers] \
        + [b["forecast"]["owner"] for b in blockers if b["forecast"]]
    return draft, notify


def _addressing_decision(store, commitment_id):
    for decision in _of_kind(store, "decision"):
        if commitment_id in decision.get("depends_on", []) and decision["status"] == "awaiting_customer_confirmation":
            return decision
    return None


def _answered(commitment, decision_id):
    return decision_id in commitment.get("evidence", []) and commitment.get("data", {}).get("customer_response")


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
            deadline = _deadline(commitment)
            resolved["summary"] = f"Commitment due {'day ' if isinstance(deadline, int) else ''}{deadline} is covered by the current forecast"
            store = _write(store, resolved, day, model, alerts, [commitment["owner"]])

    for decision in _of_kind(store, "decision"):
        data = decision.get("data", {})
        commitments = [store[c] for c in decision.get("depends_on", [])
                       if c in store and store[c]["kind"] == "commitment"]
        for commitment in commitments:
            followup_id = f"followup-{decision['id']}-{commitment['id']}"
            if decision["status"] == "awaiting_customer_confirmation" and followup_id not in store:
                store = _write(store, {
                    "id": followup_id,
                    "kind": "followup",
                    "summary": f"Confirm with the customer before the promise changes: {decision['summary']}",
                    "basis": "decision",
                    "owner": commitment["owner"],
                    "audience": decision["audience"],
                    "status": "open",
                    "due_day": data.get("approved_day", day) + 1,
                    "depends_on": [decision["id"]],
                }, day, model, alerts, [commitment["owner"]])
            if _answered(commitment, decision["id"]) and followup_id in store and store[followup_id]["status"] != "done":
                done = dict(store[followup_id])
                done["status"] = "done"
                store = _write(store, done, day, model, alerts, [done["owner"], data.get("requested_by", done["owner"])])
        if commitments and decision["status"] == "awaiting_customer_confirmation" \
                and all(_answered(c, decision["id"]) for c in commitments):
            closed = dict(store[decision["id"]])
            responses = sorted({c["data"]["customer_response"] for c in commitments})
            closed["status"] = "closed"
            closed["data"] = dict(closed.get("data", {}), customer_response=responses[0] if len(responses) == 1 else responses)
            store = _write(store, closed, day, model, alerts, [closed["owner"], data.get("requested_by", closed["owner"])])
    return store, alerts
