"""Build one person's hub from their profile and the records they may read.

Access is applied first: every rule works on visible records only, so a
highlight, a count or an action can never point at something the viewer can't
see.

Responsibility is applied second. Seeing a record is not the same as being
responsible for it. A record is in someone's scope when they own it, when it
is one of the objectives or initiatives their responsibilities name, when it
links (at any depth) to one of those, or when it depends on work they own.
Flags and actions come only from records in scope.

The rules read record kinds, links and statuses, never company names or
ticket numbers.
"""

from __future__ import annotations

from .access import visible_records
from .graph import approved_proposals, latest_forecast, upstream
from .profile import active_responsibilities, compose

# (module, record kind) -> action id. The first flagged item in hub order that
# has a rule here becomes the person's next action.
ACTION_RULES = {
    ("agile_board", "work_item"): "confirm_earliest_feasible_date_or_request_help",
    ("roadmap", "work_item"): "compare_smaller_first_release_with_delay",
    ("dependency_map", "conflict"): "verify_forecast_find_owner_draft_decision_request",
    ("decisions_due", "decision"): "approve_within_delegated_authority_or_request_another_option",
    ("what_changed", "proposal"): "acknowledge_scope_change",
    ("roadmap", "proposal"): "plan_split_release",
    ("waiting_on_others", "followup"): "track_customer_follow_up",
}

ACTION_LABELS = {
    "confirm_earliest_feasible_date_or_request_help": "Confirm the earliest feasible date or request help",
    "compare_smaller_first_release_with_delay": "Compare a smaller first release with delaying the feature",
    "verify_forecast_find_owner_draft_decision_request": "Verify the forecast, find the commitment owner and draft a decision request",
    "approve_within_delegated_authority_or_request_another_option": "Approve the scope tradeoff within delegated authority or request another option",
    "acknowledge_scope_change": "Review the proposed scope change",
    "plan_split_release": "Plan the split release",
    "track_customer_follow_up": "Track the customer follow-up",
}

DONE = {"done", "closed", "resolved", "cancelled", "superseded"}


class _Index:
    """Lookups over the visible records, plus the viewer's scope."""

    def __init__(self, records, identity, profile):
        self.by_id = {r["id"]: r for r in records}
        self.records = records
        self.identity = identity
        self.scope = set()
        for resp in active_responsibilities(profile) if profile else []:
            self.scope |= set(resp.get("scope", []))
        self.mine = {r["id"] for r in records if r["owner"] == identity}
        self.approved = approved_proposals(self.by_id)
        self._up = {}

    def of_kind(self, kind):
        return [r for r in self.records if r["kind"] == kind]

    def up(self, record_id):
        if record_id not in self._up:
            self._up[record_id] = upstream(self.by_id, record_id)
        return self._up[record_id]

    def in_scope(self, record):
        if record["owner"] == self.identity or record["id"] in self.scope:
            return True
        reach = self.up(record["id"])
        return bool(reach & self.scope) or bool(reach & self.mine)

    def open_conflicts(self):
        return [r for r in self.of_kind("conflict") if r["status"] == "open"]

    def at_risk_commitments(self):
        ids = {ref for c in self.open_conflicts() for ref in c.get("about", [])}
        return [r for r in self.of_kind("commitment") if r["id"] in ids and r["status"] == "active"]

    def commitments_on(self, work_id):
        return [r for r in self.of_kind("commitment")
                if r["status"] == "active" and work_id in self.chain_of(r["id"])]

    def chain_of(self, record_id):
        """Work a record depends on at any depth."""
        out, stack = set(), [record_id]
        while stack:
            current = self.by_id.get(stack.pop())
            for ref in (current or {}).get("depends_on", []):
                if ref not in out:
                    out.add(ref)
                    stack.append(ref)
        return out

    def forecast_for(self, work_id):
        return latest_forecast(self.by_id, work_id)


def _visible_refs(record, index):
    refs = []
    for field in ("evidence", "depends_on", "about", "supports"):
        refs += [ref for ref in record.get(field, []) if ref in index.by_id]
    refs += [r["id"] for r in index.records if record["id"] in r.get("depends_on", [])]
    return sorted({ref for ref in refs if ref != record["id"]})


def _highlights(module, identity, index):
    """Return [(record, reason)] for one module."""
    out = []
    if module == "agile_board":
        for work in index.of_kind("work_item"):
            if work["owner"] != identity:
                continue
            forecast = index.forecast_for(work["id"])
            sprint_end = work.get("data", {}).get("sprint_end_day")
            unconfirmed = forecast is not None and forecast["status"] == "unconfirmed"
            for commitment in index.commitments_on(work["id"]):
                if unconfirmed and sprint_end is not None and sprint_end > commitment.get("due_day", sprint_end):
                    out.append((work, f"Sprint ends day {sprint_end}. A commitment due day {commitment['due_day']} depends on it."))
    elif module == "roadmap":
        for commitment in index.at_risk_commitments():
            if not index.in_scope(commitment):
                continue
            for ref in commitment.get("depends_on", []):
                if ref in index.by_id:
                    out.append((index.by_id[ref], "Launch feature is at risk."))
            out.append((commitment, f"Linked customer need, due day {commitment['due_day']}."))
        for proposal in index.of_kind("proposal"):
            if proposal["owner"] == identity and proposal["id"] in index.approved:
                out.append((proposal, "Split release."))
    elif module == "ondatrace_today":
        risky_objectives = set()
        for commitment in index.at_risk_commitments():
            if index.in_scope(commitment):
                risky_objectives |= {commitment["id"]} | index.up(commitment["id"])
        for metric in index.of_kind("metric"):
            if metric["status"] == "green" and index.in_scope(metric) \
                    and (index.up(metric["id"]) | {metric["id"]}) & risky_objectives:
                out.append((metric, "Plan is green while the evidence conflicts."))
    elif module == "dependency_map":
        for conflict in index.open_conflicts():
            about = [index.by_id[r] for r in conflict.get("about", []) if r in index.by_id]
            if conflict.get("data", {}).get("question") and any(index.in_scope(r) for r in about):
                out.append((conflict, "Open conflict with an owner and a question."))
    elif module == "decisions_due":
        for decision in index.of_kind("decision"):
            if decision["owner"] != identity:
                continue
            data = decision.get("data", {})
            if decision["status"] == "requested" and data.get("escalated"):
                out.append((decision, f"Escalated. Decision needed by day {data['deadline_day']}."))
            elif decision["status"] == "awaiting_customer_confirmation":
                out.append((decision, "Awaiting customer confirmation."))
    elif module == "what_changed":
        for proposal in index.of_kind("proposal"):
            if proposal["owner"] != identity and proposal["id"] in index.approved \
                    and index.mine & index.chain_of(proposal["id"]):
                out.append((proposal, "Proposed scope change."))
    elif module == "waiting_on_others":
        for followup in index.of_kind("followup"):
            if followup["status"] != "open" or followup["owner"] == identity:
                continue
            for ref in followup.get("depends_on", []):
                decision = index.by_id.get(ref)
                if decision and decision.get("data", {}).get("requested_by") == identity:
                    out.append((followup, "Customer follow-up."))
    return out


def _due_key(record):
    return (record.get("due_date") or "9999-99-99", record.get("due_day", 10**6), record["id"])


def _changed_since(record, since):
    if since is None:
        return False
    if isinstance(since, str):
        return (record.get("updated_date") or "") > since
    return record.get("updated_day", -1) > since


def _plain_items(module, identity, index, since=None):
    """Ordinary contents of a module, shown below anything flagged."""
    item_type = lambda r: r.get("data", {}).get("type")
    open_ = lambda r: r["status"] not in DONE
    if module == "agile_board":
        return sorted((r for r in index.of_kind("work_item")
                       if r["owner"] == identity and item_type(r) not in ("review", "request", "incident") and open_(r)), key=_due_key)
    if module == "review_inbox":
        return sorted((r for r in index.of_kind("work_item")
                       if r["owner"] == identity and item_type(r) == "review" and open_(r)), key=_due_key)
    if module == "intake_queue":
        return sorted((r for r in index.of_kind("work_item")
                       if r["owner"] == identity and item_type(r) in ("request", "incident") and open_(r)), key=_due_key)
    if module == "my_next_actions":
        return sorted((r for r in index.records if r["kind"] in ("followup", "commitment")
                       and r["owner"] == identity and open_(r) and not r.get("data", {}).get("waiting_on")), key=_due_key)
    if module == "waiting_on_others":
        return sorted((r for r in index.records if r.get("data", {}).get("waiting_on") and open_(r)), key=_due_key)
    if module == "what_changed":
        return [r for r in index.records if _changed_since(r, since) and index.in_scope(r)]
    if module == "kpi_exceptions":
        return [r for r in index.of_kind("metric") if r["status"] in ("red", "amber") and index.in_scope(r)]
    if module == "roadmap":
        return [r for r in index.of_kind("work_item") + index.of_kind("proposal") if index.in_scope(r)]
    if module == "decision_log":
        return [r for r in index.of_kind("decision") if index.in_scope(r)]
    if module == "dependency_map":
        return [r for r in index.of_kind("commitment") if r.get("depends_on") and index.in_scope(r)]
    if module == "decisions_due":
        return [r for r in index.of_kind("decision") if r["owner"] == identity and r["status"] == "requested"]
    return []


def _action_target(module, record, index):
    """The record the action works on. Confirming a date works on the forecast."""
    if module == "agile_board":
        forecast = index.forecast_for(record["id"])
        if forecast is not None:
            return forecast["id"]
    return record["id"]


def build_view(identity: str, profile: dict, store, model: dict, registry: dict, since=None) -> dict:
    """The hub view model for one identity at one moment."""
    visible = visible_records(identity, store, model)
    index = _Index(visible, identity, profile)
    modules = []
    highlights = []
    action = None
    for entry in compose(profile, registry):
        found = _highlights(entry["type"], identity, index)
        items = []
        for record, reason in found:
            item = {
                "module": entry["type"], "record": record["id"], "reason": reason,
                "summary": record["summary"], "basis": record["basis"],
                "evidence": _visible_refs(record, index), "flagged": True,
            }
            items.append(item)
            highlights.append(item)
            rule = ACTION_RULES.get((entry["type"], record["kind"]))
            if action is None and rule and not (record["kind"] == "decision" and record["status"] != "requested"):
                action = {"id": rule, "label": ACTION_LABELS[rule], "target": _action_target(entry["type"], record, index)}
        flagged = {record["id"] for record, _ in found}
        for record in _plain_items(entry["type"], identity, index, since):
            if record["id"] in flagged:
                continue
            flagged.add(record["id"])
            reason = None
            if record.get("data", {}).get("waiting_on"):
                reason = f"Waiting on {record['data']['waiting_on']}."
            elif record.get("due_date"):
                reason = f"Due {record['due_date']}."
            items.append({
                "module": entry["type"], "record": record["id"], "reason": reason,
                "summary": record["summary"], "basis": record["basis"],
                "evidence": _visible_refs(record, index), "flagged": False,
            })
        if entry["type"] == "recurring_checklist" and profile:
            for routine in profile.get("routines", []):
                items.append({"module": entry["type"], "record": None,
                              "reason": routine["cadence"].replace("_", " ").capitalize() + ".",
                              "summary": routine["summary"], "basis": None, "evidence": [], "flagged": False})
        modules.append({"type": entry["type"], "title": entry.get("title"), "items": items, "empty": not items})
    if action is None:
        # Nothing flagged needs this person, so the next step is their most urgent own item.
        for kind in ("my_next_actions", "intake_queue", "review_inbox"):
            module = next((m for m in modules if m["type"] == kind and m["items"]), None)
            if module:
                first = module["items"][0]
                action = {"id": "work_on_item", "label": first["summary"], "target": first["record"]}
                break
    decisions_due = [h["record"] for h in highlights
                     if h["module"] == "decisions_due" and index.by_id[h["record"]]["status"] == "requested"]
    return {
        "identity": identity,
        "modules": modules,
        "highlights": [{k: h[k] for k in ("module", "record", "reason")} for h in highlights],
        "decisions_due": decisions_due,
        "action": action,
        "records_visible": len(visible),
        "records": {r["id"]: {"summary": r["summary"], "basis": r["basis"], "kind": r["kind"], "status": r["status"]}
                    for r in visible},
    }
