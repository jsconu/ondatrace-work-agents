"""Change detection and decision follow-through.

Runs after every applied event and derives records nobody should have to write
by hand: a conflict when a promise depends on work that won't make it, a
customer follow-up for each commitment an approved decision touches, and
closure once the customer's answer is recorded.

Rules:
- Every derived record is worked out only from records all of its readers can
  see. A conflict reasons over shared_subset(store, commitment audience),
  including which decision addresses it. A follow-up or closure is written
  only when the decision's readers can see the commitment and the other way
  round. A private record can't change a shared status, id or alert.
- Dependencies are followed through any number of steps, through work and
  other commitments, and every blocker is reported.
- A newer forecast replaces an older one. Nothing replaces a promise.
- Idempotent: core.contracts.write_record writes only real changes.
- Every record detection derives carries data.derived_by ("detect" here,
  "detectors" for the pattern library), so derived records are easy to tell
  from people's own and only derived records are ever cleaned up.
- Nothing here writes to an external system or sends a message. Alerts are hub
  entries for people who can read the record, marked "act" for people who
  need to do something and "inform" for people who need to know.
"""

from __future__ import annotations

from datetime import date, timedelta

from .access import can_read, covers
from .contracts import write_record
from .detectors import ALL, resolve_missing, run as run_detectors
from .graph import depends_closure, shared_subset
from .risk import blockers, deadline, describe, finish_phrase
from .status import is_live, is_promise


def _of_kind(store, kind):
    return sorted((r for r in store.values() if r["kind"] == kind), key=lambda r: r["id"])


class _Writer:
    """Writes derived records and collects alerts for the people they concern."""

    def __init__(self, store, day, model, today=None, org=None):
        self.store, self.model, self.alerts, self.org, self.day = store, model, [], org, day
        self.stamp = {"updated_day": day, **({"updated_date": today} if today else {})}

    def write(self, draft, act=(), inform=()):
        self.store, record = write_record(self.store, draft, self.model, stamp=self.stamp)
        if record is None:
            return
        capacities = {}
        if self.org is not None:
            act, inform, capacities = self.org.route(act, inform, record, self.store, self.day)
        roles = {who: "inform" for who in inform}
        roles.update({who: "act" for who in act})
        for who in sorted(roles):
            if can_read(who, record, self.model):
                alert = {"to": who, "record": record["id"], "version": record["version"],
                         "status": record["status"], "role": roles[who], "day": self.stamp["updated_day"]}
                if who in capacities:
                    alert["capacity"] = capacities[who]
                self.alerts.append(alert)


def _conflict_draft(shared, commitment):
    found = blockers(shared, commitment)
    if not found:
        return None, [], []
    due = deadline(commitment)
    worst = max(found, key=lambda b: (b["delivery"], b["work"]["id"]))
    if worst["confirmed"]:
        summary = f"Commitment due {describe(due)} will not hold as promised. Engineering confirms {describe(worst['delivery'])}"
        question = f"Does the customer need full scope by {describe(due)}, or would a smaller first release work?"
    else:
        phrase = finish_phrase(worst["delivery"], False)
        where = f"sits in a sprint ending {describe(worst['delivery'])}" if phrase.startswith("Sprint") \
            else f"is planned to finish {describe(worst['delivery'])}"
        summary = f"Commitment due {describe(due)} may not hold. Its dependency {where} with no confirmed date"
        question = (f"Has engineering confirmed an earliest feasible date, and does the customer "
                    f"need full scope by {describe(due)}?")
    late = [b for b in found if b["work"] is not commitment]
    if worst["work"] is commitment:
        summary = f"Commitment due {describe(due)} may not hold. The current forecast is {describe(worst['delivery'])}"
        question = f"Do they need it by {describe(due)}, or can you agree on {describe(worst['delivery'])}?"
    if len(late) > 1:
        summary += f". {len(late)} pieces of work are late"
    draft = {
        "id": f"conflict-{commitment['id']}",
        "kind": "conflict",
        "summary": summary,
        "basis": "inference",
        "owner": commitment["owner"],
        "audience": commitment["audience"],
        "status": "open",
        "about": [commitment["id"]] + sorted({b["forecast"]["id"] for b in found if b["forecast"]}),
        "data": {
            "derived_by": "detect",
            "question": question,
            "evidence_quality": "high" if worst["confirmed"] else "low",
            "deadline": due,
            "blocking": sorted(b["work"]["id"] for b in found),
            "blocking_detail": [{"work": b["work"]["id"], "delivery": b["delivery"], "confirmed": b["confirmed"]}
                                for b in sorted(found, key=lambda b: b["work"]["id"])],
        },
    }
    act = [commitment["owner"]] + [b["work"]["owner"] for b in found]
    chain = [shared[i]["owner"] for i in depends_closure(shared, commitment["id"]) if i in shared]
    inform = [b["forecast"]["owner"] for b in found if b["forecast"]] + chain
    return draft, act, inform


def _addressing_decision(shared, commitment_id):
    for decision in _of_kind(shared, "decision"):
        if commitment_id in decision.get("depends_on", []) and decision["status"] == "awaiting_customer_confirmation":
            return decision
    return None


def _follow_up_due(decision_data, stamp):
    """The day after approval, as a date in date-based hubs and a day number otherwise."""
    if decision_data.get("approved_date"):
        return {"due_date": (date.fromisoformat(decision_data["approved_date"]) + timedelta(days=1)).isoformat()}
    if stamp.get("updated_date") and "approved_day" not in decision_data:
        return {"due_date": (date.fromisoformat(stamp["updated_date"]) + timedelta(days=1)).isoformat()}
    return {"due_day": decision_data.get("approved_day", stamp["updated_day"]) + 1}


def _answered(commitment, decision_id):
    return decision_id in commitment.get("evidence", []) and commitment.get("data", {}).get("customer_response")


def _upstream_notices(w, commitment, draft, notices):
    """Tell blockers who can't read the promise, but only if its owner opted in.

    Whether to reveal that something depends on someone's work is the promise
    owner's call: data.share_with_upstream on the commitment. The notice goes
    only to the blocker, says only when the work is needed and who to contact,
    and points only at the blocker's own work.
    """
    readers = commitment["audience"]
    unreachable = []
    for detail in draft["data"]["blocking_detail"]:
        work = w.store[detail["work"]]
        if can_read(work["owner"], {"audience": readers}, w.model):
            continue
        unreachable.append(work["owner"])
        if commitment.get("data", {}).get("share_with_upstream") is not True:
            continue
        due = draft["data"]["deadline"]
        notice_id = f"notice-{commitment['id']}-{work['id']}"
        notices.add(notice_id)
        w.write({
            "id": notice_id, "kind": "risk", "basis": "inference", "status": "open",
            "summary": f"Work that depends on yours needs it by {describe(due)}. Contact {commitment['owner']}",
            "owner": work["owner"], "audience": f"personal:{work['owner']}", "about": [work["id"]],
            "data": {"pattern": "dependency-notice", "derived_by": "detect", "needed_by": due,
                     "contact": commitment["owner"], "work": work["id"]},
        }, act=[work["owner"]])
    if unreachable:
        draft["data"]["unreachable_blockers"] = sorted(set(unreachable))


def _conflicts(w):
    notices = set()
    for commitment in sorted((r for r in w.store.values() if is_promise(r) and is_live(r)), key=lambda r: r["id"]):
        shared = shared_subset(w.store, commitment["audience"], w.model)
        draft, act, inform = _conflict_draft(shared, commitment)
        existing = w.store.get(f"conflict-{commitment['id']}")
        if draft is not None:
            decision = _addressing_decision(shared, commitment["id"])
            if decision is not None:
                draft["status"] = "addressed"
                draft["data"]["addressed_by"] = decision["id"]
                act, inform = [], [commitment["owner"]]
            else:
                _upstream_notices(w, commitment, draft, notices)
            w.write(draft, act, inform)
        elif existing is not None and existing["status"] != "resolved":
            resolved = dict(existing)
            resolved["status"] = "resolved"
            resolved["summary"] = f"Commitment due {describe(deadline(commitment))} is covered by the current forecast"
            w.write(resolved, inform=[commitment["owner"]])
    resolve_missing(w, notices, lambda r: r.get("data", {}).get("pattern") == "dependency-notice"
                    and r.get("data", {}).get("derived_by") == "detect" and r["id"].startswith("notice-"))


def _follow_through(w):
    for decision in _of_kind(w.store, "decision"):
        data = decision.get("data", {})
        # Only commitments the decision's readers can see, and whose owners can see the decision.
        commitments = [w.store[c] for c in decision.get("depends_on", [])
                       if c in w.store and w.store[c]["kind"] == "commitment"
                       and covers(decision["audience"], w.store[c]["audience"], w.model)
                       and can_read(w.store[c]["owner"], decision, w.model)]
        for commitment in commitments:
            followup_id = f"followup-{decision['id']}-{commitment['id']}"
            legacy = w.store.get(f"followup-{decision['id']}")
            if len(commitments) == 1 and legacy is not None and followup_id not in w.store \
                    and decision["id"] in legacy.get("depends_on", []):
                followup_id = legacy["id"]  # created before follow-ups were named per commitment
            if decision["status"] == "awaiting_customer_confirmation" and followup_id not in w.store:
                w.write({
                    "id": followup_id,
                    "kind": "followup",
                    "summary": f"Confirm with the customer before the promise changes: {decision['summary']}",
                    "basis": "decision",
                    "owner": commitment["owner"],
                    "audience": decision["audience"],
                    "status": "open",
                    **_follow_up_due(data, w.stamp),
                    "depends_on": [decision["id"]],
                    "data": {"derived_by": "detect"},
                }, act=[commitment["owner"]])
            followup = w.store.get(followup_id)
            if _answered(commitment, decision["id"]) and followup and followup["status"] != "done":
                w.write(dict(followup, status="done"), inform=[followup["owner"], data.get("requested_by", followup["owner"])])
        if commitments and decision["status"] == "awaiting_customer_confirmation" \
                and all(_answered(c, decision["id"]) for c in commitments):
            responses = sorted({c["data"]["customer_response"] for c in commitments})
            closed = dict(w.store[decision["id"]], status="closed")
            closed["data"] = dict(closed.get("data", {}), customer_response=responses[0] if len(responses) == 1 else responses)
            w.write(closed, inform=[closed["owner"], data.get("requested_by", closed["owner"])])


def detect(store, day, model, today=None, org=None, detectors=None):
    """Run every detector once. Returns (store, alerts).

    Pass an Organization to route alerts through reporting lines, approval
    rights and capacities. Without one, alerts go to owners only.
    detectors: the pattern library to run after schedule conflicts and decision
    follow-through (default: every built-in detector in core.detectors).
    """
    w = _Writer(store, day, model, today, org)
    _conflicts(w)
    _follow_through(w)
    run_detectors(w, ALL if detectors is None else detectors)
    return w.store, w.alerts
