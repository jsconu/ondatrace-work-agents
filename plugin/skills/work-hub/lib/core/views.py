"""Build one person's hub from their profile and the records they may read.

Access is applied first: every rule works on visible records only, so a
highlight, a count or an action can never point at something the viewer can't
see.

Each specialist module uses the responsibilities that selected it. Shared
feeds span responsibilities. A dependency may explain why a release is at
risk without making the dependency owner responsible for that release.

The rules read record kinds, links and statuses, never company names or
ticket numbers.
"""

from __future__ import annotations

from .access import visible_records
from .graph import APPROVED_DECISION, approved_proposals, depends_closure, latest_forecast, reachable
from .risk import deadline, describe, finish_phrase
from .profile import active_responsibilities, compose

# (module, record kind) -> action id. The first flagged item in hub order that
# has a rule here becomes the person's next action. _next_step moves on from
# these when the step has already been taken.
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
    "offer_partial_delivery_or_request_help": "Work out what you can deliver by the date it's needed, or request help",
    "review_open_proposal": "Check whether the proposed plan works for your part",
    "follow_proposal_to_decision": "Follow your proposal through to a decision",
    "follow_up_on_decision_request": "Follow up on the decision request",
    "acknowledge_scope_change": "Update your plan for the approved scope change",
    "plan_split_release": "Plan the split release",
    "track_customer_follow_up": "Track the customer follow-up",
}

DONE = {"done", "closed", "resolved", "cancelled", "superseded"}
# A proposal in one of these states needs nothing more from anyone.
SETTLED_PROPOSAL = DONE | {"approved", "approved_internally", "rejected", "declined", "withdrawn"}


class _Index:
    """Lookups over the visible records, plus the viewer's scope."""

    def __init__(self, records, identity, profile, registry):
        self.by_id = {r["id"]: r for r in records}
        self.records = records
        self.identity = identity
        self.scope = set()
        self.module_scopes = {}
        self.spans = {name: spec.get("spans_responsibilities", False) for name, spec in registry["modules"].items()}
        for resp in active_responsibilities(profile):
            scope = set(resp.get("scope", []))
            self.scope.update(scope)
            for module in registry["signals"][resp["signal"]]["modules"]:
                self.module_scopes.setdefault(module, set()).update(scope)
        self.owned_ids = {r["id"] for r in records if r["owner"] == identity}
        self.approved = approved_proposals(self.by_id)
        self._reach = {}
        self._assign = {}

    def of_kind(self, kind):
        return [r for r in self.records if r["kind"] == kind]

    def reachable(self, record_id):
        if record_id not in self._reach:
            self._reach[record_id] = reachable(self.by_id, record_id)
        return self._reach[record_id]

    def assignments(self, record_id):
        """What a record rolls up to through supports and about links (cached)."""
        if record_id not in self._assign:
            self._assign[record_id] = reachable(self.by_id, record_id, ("supports", "about"))
        return self._assign[record_id]

    def in_scope(self, record, module, flag=True):
        """Is this record this person's business in this module?

        flag=False asks only whether to list it: a person's own records are
        always listed. Flags and next steps (flag=True) follow the scope of the
        responsibility that selected the module.
        """
        if not flag and record["owner"] == self.identity:
            return True
        # A dependency can affect another team without transferring ownership
        # of that team's release. Use the module's own assignment links first.
        # Unscoped modules fall back to personal work. The change feed spans roles.
        if not self.spans.get(module) and self.scope:
            scope = self.module_scopes.get(module, set())
            if not scope:
                return record["owner"] == self.identity
            if record["id"] in scope:
                return True
            assignments = self.assignments(record["id"])
            if assignments & scope:
                return True
            if assignments or record["id"] in self.scope:
                return False
            return record["owner"] == self.identity or bool(depends_closure(self.by_id, record["id"]) & scope)

        if record["owner"] == self.identity or record["id"] in self.scope:
            return True
        reach = self.reachable(record["id"])
        return bool(reach & self.scope) or bool(reach & self.owned_ids)

    def depends_on_mine(self, record_id):
        return bool(depends_closure(self.by_id, record_id) & self.owned_ids)

    def shadows_my_record(self, record):
        """A shared copy of one of my own records, already shown in full."""
        source = record.get("source", {}).get("id", "")
        original = self.by_id.get(source[len("record:"):]) if source.startswith("record:") else None
        return original is not None and original["owner"] == self.identity and record["owner"] == self.identity

    def open_conflicts(self):
        return [r for r in self.of_kind("conflict") if r["status"] == "open"]

    def at_risk_commitments(self):
        ids = {ref for c in self.open_conflicts() for ref in c.get("about", [])}
        return [r for r in self.of_kind("commitment") if r["id"] in ids and r["status"] == "active"]



def _visible_refs(record, index):
    refs = []
    for field in ("evidence", "depends_on", "about", "supports"):
        refs += [ref for ref in record.get(field, []) if ref in index.by_id]
    refs += [r["id"] for r in index.records if record["id"] in r.get("depends_on", [])]
    return sorted({ref for ref in refs if ref != record["id"]})


def _flag_agile_board(identity, index):
    module, out = "agile_board", []
    # Read the conflict detection wrote, so the flag can't disagree with it.
    for conflict in index.open_conflicts():
        due = conflict.get("data", {}).get("deadline")
        for detail in conflict.get("data", {}).get("blocking_detail", []):
            work = index.by_id.get(detail["work"])
            if work is None or work["owner"] != identity or due is None:
                continue
            lead = finish_phrase(detail["delivery"], detail["confirmed"]) + "."
            out.append((work, f"{lead} A commitment due {describe(due)} depends on it."))
    # A promise owner outside my team may have opted in to telling me.
    flagged = {record["id"] for record, _ in out}
    for notice in index.of_kind("risk"):
        data = notice.get("data", {})
        if data.get("pattern") != "dependency-notice":
            continue
        work = index.by_id.get(data.get("work"))
        if notice["status"] == "open" and work is not None \
                and work["owner"] == identity and work["id"] not in flagged:
            flagged.add(work["id"])
            out.append((work, f"Needed by {describe(data['needed_by'])} for work that depends on it. "
                              f"Contact {data['contact']}."))
    return out


def _flag_roadmap(identity, index):
    module, out = "roadmap", []
    for commitment in index.at_risk_commitments():
        if not index.in_scope(commitment, module):
            continue
        for ref in commitment.get("depends_on", []):
            if ref in index.by_id:
                out.append((index.by_id[ref], "Launch feature is at risk."))
        out.append((commitment, f"Linked customer need, due {describe(deadline(commitment))}."))
    for proposal in index.of_kind("proposal"):
        if proposal["owner"] == identity and proposal["id"] in index.approved and index.in_scope(proposal, module):
            out.append((proposal, "Split release."))
    return out


def _flag_ondatrace_today(identity, index):
    module, out = "ondatrace_today", []
    # Only the objectives an at-risk commitment directly supports. Walking further up
    # would tie unrelated plans together through a shared parent objective.
    risky = set()
    for commitment in index.at_risk_commitments():
        if index.in_scope(commitment, module):
            risky |= {commitment["id"]} | set(commitment.get("supports", []))
    for metric in index.of_kind("metric"):
        related = set(metric.get("supports", [])) | set(metric.get("about", []))
        if metric["status"] == "green" and index.in_scope(metric, module) and related & risky:
            out.append((metric, "Plan is green while the evidence conflicts."))
    return out


def _flag_dependency_map(identity, index):
    module, out = "dependency_map", []
    for conflict in index.open_conflicts():
        # Forecasts are evidence. Route the question by the promise at risk.
        about = [index.by_id[r] for r in conflict.get("about", [])
                 if r in index.by_id and index.by_id[r]["kind"] == "commitment"]
        if conflict.get("data", {}).get("question") and any(index.in_scope(r, module) for r in about):
            out.append((conflict, "Open conflict with an owner and a question."))
    return out


def _flag_decisions_due(identity, index):
    module, out = "decisions_due", []
    for decision in index.of_kind("decision"):
        if decision["owner"] != identity:
            continue
        data = decision.get("data", {})
        if decision["status"] == "requested" and data.get("escalated"):
            out.append((decision, f"Escalated. Decision needed by day {data['deadline_day']}."))
        elif decision["status"] == "awaiting_customer_confirmation":
            out.append((decision, "Awaiting customer confirmation."))
    return out


def _flag_what_changed(identity, index):
    module, out = "what_changed", []
    covered = set()
    for proposal in index.of_kind("proposal"):
        if proposal["owner"] != identity and proposal["id"] in index.approved \
                and index.depends_on_mine(proposal["id"]):
            out.append((proposal, "Approved scope change."))
            covered.add(index.approved[proposal["id"]])
    for decision in index.of_kind("decision"):
        if decision["id"] in covered or decision["owner"] == identity:
            continue
        if decision["status"] in APPROVED_DECISION and decision.get("data", {}).get("approved_option") \
                and index.depends_on_mine(decision["id"]):
            out.append((decision, "An approved decision changes the plan for your work."))
    return out


def _flag_waiting_on_others(identity, index):
    module, out = "waiting_on_others", []
    for followup in index.of_kind("followup"):
        if followup["status"] != "open" or followup["owner"] == identity:
            continue
        for ref in followup.get("depends_on", []):
            decision = index.by_id.get(ref)
            if decision and decision.get("data", {}).get("requested_by") == identity:
                out.append((followup, "Customer follow-up."))
    return out


# One flag rule per module. A module without a rule never flags anything; it
# only lists items. Adding a module means adding one function here and one
# entry in modules/registry.json, not another branch in a growing chain.
FLAG_RULES = {
    "agile_board": _flag_agile_board,
    "roadmap": _flag_roadmap,
    "ondatrace_today": _flag_ondatrace_today,
    "dependency_map": _flag_dependency_map,
    "decisions_due": _flag_decisions_due,
    "what_changed": _flag_what_changed,
    "waiting_on_others": _flag_waiting_on_others,
}


def _highlights(module, identity, index):
    """Return [(record, reason)] for one module."""
    rule = FLAG_RULES.get(module)
    return rule(identity, index) if rule else []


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
        own = sorted((r for r in index.records if r["kind"] in ("followup", "commitment")
                      and r["owner"] == identity and open_(r) and not r.get("data", {}).get("waiting_on")), key=_due_key)
        # Findings from the detector library that this person owns, worst kinds first.
        rank = {"conflict": 0, "risk": 1, "observation": 2}
        found = sorted((r for r in index.records if r.get("data", {}).get("pattern") and r["owner"] == identity
                        and r["status"] == "open"), key=lambda r: (rank.get(r["kind"], 3), r["id"]))
        return own + found
    if module == "waiting_on_others":
        return sorted((r for r in index.records if r.get("data", {}).get("waiting_on")
                       and open_(r) and index.in_scope(r, module, flag=False)), key=_due_key)
    if module == "what_changed":
        return [r for r in index.records if _changed_since(r, since) and index.in_scope(r, module, flag=False)]
    if module == "kpi_exceptions":
        return [r for r in index.of_kind("metric") if r["status"] in ("red", "amber") and index.in_scope(r, module, flag=False)]
    if module == "roadmap":
        return [r for r in index.of_kind("work_item") + index.of_kind("proposal") if index.in_scope(r, module, flag=False)]
    if module == "decision_log":
        return [r for r in index.of_kind("decision") if index.in_scope(r, module, flag=False)]
    if module == "dependency_map":
        findings = [r for r in index.records if r.get("data", {}).get("pattern") and r["status"] == "open"
                    and r["owner"] != identity and index.in_scope(r, module, flag=False)]
        return [r for r in index.of_kind("commitment") if r.get("depends_on") and index.in_scope(r, module, flag=False)] + findings
    if module == "decisions_due":
        return [r for r in index.of_kind("decision") if r["owner"] == identity and r["status"] == "requested"]
    return []


def _open_proposal(identity, index, work_id):
    """An undecided proposal that depends on this work. The viewer's own comes first."""
    found = [r for r in index.of_kind("proposal")
             if r["status"] not in SETTLED_PROPOSAL and r["id"] not in index.approved
             and work_id in depends_closure(index.by_id, r["id"])]
    return min(found, key=lambda r: (r["owner"] != identity, r["id"]), default=None)


def _next_step(module, record, identity, index):
    """(action id, the record it works on) for a flagged item, or None.

    The flag stays up while the problem is open, but the step moves on: nobody
    is asked to confirm a confirmed date, weigh options they have already
    proposed, or draft a decision request that has already been sent. Only
    visible records count, so a step never hints at one the viewer can't read.
    """
    rule = ACTION_RULES.get((module, record["kind"]))
    if rule is None or (record["kind"] == "decision" and record["status"] != "requested"):
        return None
    target = record["id"]
    if record["kind"] == "work_item":
        confirmed = False
        if module == "agile_board":
            # Confirming a date works on the forecast.
            forecast = latest_forecast(index.by_id, record["id"])
            if forecast is not None:
                target, confirmed = forecast["id"], forecast["status"] == "confirmed"
            if not confirmed:
                return rule, target
        proposal = _open_proposal(identity, index, record["id"])
        if proposal is not None:
            own = proposal["owner"] == identity
            return "follow_proposal_to_decision" if own else "review_open_proposal", proposal["id"]
        if confirmed:
            return "offer_partial_delivery_or_request_help", target
    if module == "dependency_map":
        about = set(record.get("about", []))
        requested = sorted((r for r in index.of_kind("decision") if r["status"] == "requested"
                            and about & set(r.get("depends_on", []))), key=lambda r: r["id"])
        if requested:
            mine = requested[0]["owner"] == identity
            return ACTION_RULES[("decisions_due", "decision")] if mine else "follow_up_on_decision_request", requested[0]["id"]
    return rule, target


def build_view(identity: str, profile: dict, store, model: dict, registry: dict, since=None) -> dict:
    """The hub view model for one identity at one moment."""
    visible = visible_records(identity, store, model)
    layout = compose(profile, registry)
    index = _Index(visible, identity, profile, registry)
    modules = []
    highlights = []
    action = None
    for entry in layout:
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
            step = _next_step(entry["type"], record, identity, index) if action is None else None
            if step:
                action = {"id": step[0], "label": ACTION_LABELS[step[0]], "target": step[1]}
        flagged = {record["id"] for record, _ in found}
        for record in _plain_items(entry["type"], identity, index, since):
            if record["id"] in flagged or index.shadows_my_record(record):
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
