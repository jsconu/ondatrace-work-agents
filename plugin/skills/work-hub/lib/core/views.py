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
from .graph import approved_proposals, depends_closure, latest_forecast, reachable
from .risk import deadline, describe, finish_phrase
from .profile import active_responsibilities, compose
from .status import is_decided, is_live, is_promise

# (module, record kind) -> action id for a flagged item. _next_step moves on
# from these when the step has already been taken.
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

# How next steps compete, most urgent first.
AT_RISK, DECIDE, OVERDUE, FOLLOW_THROUGH, DATED, UNDATED = range(6)
FLAG_RANK = {
    ("agile_board", "work_item"): AT_RISK,
    ("roadmap", "work_item"): AT_RISK,
    ("dependency_map", "conflict"): AT_RISK,
    ("decisions_due", "decision"): DECIDE,
}
# Findings that say a promise is in danger. Schedule conflicts carry no pattern.
RISK_PATTERNS = {None, "dependency-notice", "scope-discrepancy", "financial-exposure"}

# The section that lists each type of work. Work without its section in the
# layout is listed under my_next_actions, so nothing the person owns is hidden.
HOME = {"review": "review_inbox", "request": "intake_queue", "incident": "intake_queue"}


class _Index:
    """Lookups over the visible records, plus the viewer's scope."""

    def __init__(self, records, identity, profile, registry, layout=()):
        self.by_id = {r["id"]: r for r in records}
        self.records = records
        self.identity = identity
        self.layout = set(layout)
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

    def upstream_of_mine(self):
        """Everything my unfinished work depends on, however far back."""
        return {ref for r in self.records if r["owner"] == self.identity and is_live(r)
                for ref in depends_closure(self.by_id, r["id"])}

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
        """{promise id: the work that makes it late}, for live promises with an open conflict."""
        found = {}
        for conflict in self.open_conflicts():
            for ref in conflict.get("about", []):
                record = self.by_id.get(ref)
                if record is not None and is_promise(record) and is_live(record):
                    found.setdefault(ref, set()).update(conflict.get("data", {}).get("blocking", []))
        return found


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
            if work is None or work["kind"] != "work_item" or work["owner"] != identity or due is None:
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
    for commitment_id, late in sorted(index.at_risk_commitments().items()):
        commitment = index.by_id[commitment_id]
        if not index.in_scope(commitment, module):
            continue
        for ref in commitment.get("depends_on", []):
            # Only what makes the promise late, directly or further down. Finished work isn't at risk.
            if ref in index.by_id and ({ref} | depends_closure(index.by_id, ref)) & late:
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
    for commitment in (index.by_id[c] for c in index.at_risk_commitments()):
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
                 if r in index.by_id and is_promise(index.by_id[r])]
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
            due = data.get("deadline_day", decision.get("due_date", decision.get("due_day")))
            out.append((decision, "Escalated. " + (f"Decision needed by {describe(due)}." if due is not None
                                                   else "Decision needed.")))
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
        if is_decided(decision) and decision.get("data", {}).get("approved_option") \
                and index.depends_on_mine(decision["id"]):
            out.append((decision, "An approved decision changes the plan for your work."))
    return out


def _flag_waiting_on_others(identity, index):
    module, out = "waiting_on_others", []
    for followup in index.of_kind("followup"):
        if not is_live(followup) or followup["owner"] == identity:
            continue
        for ref in followup.get("depends_on", []):
            decision = index.by_id.get(ref)
            if decision and decision.get("data", {}).get("requested_by") == identity:
                out.append((followup, "Customer follow-up."))
    return out


# One flag rule per module. A module without a rule never flags anything; it
# only lists items. Adding a module means adding one function here and one
# entry in modules/registry.json. A new module also needs a rule in
# _plain_items saying what it lists. A test fails if it has neither.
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


def _plain_items(module, identity, index, changes, told):
    """Ordinary contents of a module, shown below anything flagged."""
    home = lambda r: HOME.get(r.get("data", {}).get("type"), "agile_board")
    waiting = lambda r: r.get("data", {}).get("waiting_on")
    mine = [r for r in index.records if r["owner"] == identity and is_live(r)]
    if module in ("agile_board", "review_inbox", "intake_queue"):
        return sorted((r for r in mine if r["kind"] == "work_item" and home(r) == module), key=_due_key)
    if module == "my_next_actions":
        own = sorted((r for r in mine if not waiting(r) and (
            r["kind"] in ("followup", "commitment")
            or (r["kind"] == "work_item" and home(r) not in index.layout)
            or (r["kind"] == "decision" and r["status"] == "requested" and "decisions_due" not in index.layout))),
            key=_due_key)
        # Findings from the detector library that this person owns, worst kinds first.
        rank = {"conflict": 0, "risk": 1, "observation": 2}
        found = sorted((r for r in index.records if r.get("data", {}).get("pattern") and r["owner"] == identity
                        and r["status"] == "open"), key=lambda r: (rank.get(r["kind"], 3), r["id"]))
        return own + found
    if module == "waiting_on_others":
        return sorted((r for r in index.records if waiting(r)
                       and is_live(r) and index.in_scope(r, module, flag=False)), key=_due_key)
    if module == "what_changed":
        upstream = index.upstream_of_mine() if changes else set()
        return [r for r in index.records if r["id"] in told or (r["id"] in changes and (
            r["id"] in upstream or index.in_scope(r, module, flag=False)))]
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
             if is_live(r) and r["id"] not in index.approved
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


def _due(record):
    return record.get("due_date") or record.get("data", {}).get("sprint_end_date")


def _own_steps(identity, index, today):
    """The person's own open work as candidate next steps: overdue, then due soonest, then undated."""
    order = {"decision": 0, "commitment": 1, "followup": 1, "work_item": 2}
    out = []
    for record in index.records:
        if record["owner"] != identity or record["kind"] not in order or not is_live(record) \
                or record.get("data", {}).get("waiting_on") or record["status"] in ("on_hold", "waiting") \
                or index.shadows_my_record(record):
            continue
        due = _due(record)
        if record["kind"] == "decision":
            rank, action, label = DECIDE, "make_decision", f"Decide: {record['summary']}"
        else:
            action, label = "work_on_item", record["summary"]
            if due and today and due <= today:
                rank = OVERDUE
                label += " (due today)" if due == today else f" (overdue since {due})"
            else:
                rank = DATED if due or record.get("due_day") is not None else UNDATED
        key = (due or "9999-99-99", record.get("due_day", 10**6), record["status"] in ("backlog", "planned"),
               order[record["kind"]], record["id"])
        out.append((rank, 2, key, {"id": action, "label": label, "target": record["id"]}))
    return out


def _needs_you(identity, index, alerts):
    """What this person must act on, most urgent first: [(rank, entry)]."""
    out = []
    for record_id in sorted({a["record"] for a in alerts if a["to"] == identity and a["role"] == "act"}):
        record = index.by_id.get(record_id)
        if record is None:
            continue
        data = record.get("data", {})
        pattern = data.get("pattern")
        rank = FOLLOW_THROUGH
        summary = record["summary"]
        if record["kind"] in ("conflict", "risk") and pattern in RISK_PATTERNS:
            rank = AT_RISK
            promise = index.by_id.get((record.get("about") or [None])[0])
            if pattern is None and promise is not None:
                summary = f"{promise['summary']}: {summary}"
        elif pattern == "decision-contradiction":
            rank = DECIDE
        out.append((rank, {"record": record_id, "summary": summary, "question": data.get("question")}))
    return sorted(out, key=lambda e: (e[0], index.by_id[e[1]["record"]].get("data", {}).get("deadline") is None,
                                      str(index.by_id[e[1]["record"]].get("data", {}).get("deadline")), e[1]["record"]))


def build_view(identity: str, profile: dict, store, model: dict, registry: dict,
               changes=None, alerts=(), today=None) -> dict:
    """The workspace view model for one identity at one moment.

    changes: {record id: what changed} since the person last looked.
    alerts: what detection sent. "act" goes to needs_you, "inform" to what_changed.
    today: an ISO date, so overdue work can be told apart. Leave it out for day numbers.
    """
    changes = changes or {}
    visible = visible_records(identity, store, model)
    layout = compose(profile, registry)
    index = _Index(visible, identity, profile, registry, [e["type"] for e in layout])
    needs_you = _needs_you(identity, index, alerts)
    acting = {entry["record"] for _, entry in needs_you}
    told = {a["record"] for a in alerts if a["to"] == identity and a["role"] == "inform"
            and a["record"] in changes} - acting
    modules = []
    highlights = []
    # Candidate next steps: (rank, flagged items before alerts before own work, order, action).
    steps = [(rank, 1, (n,), {"id": "act_on_alert", "label": f"Look into this: {entry['summary']}", "target": entry["record"]})
             for n, (rank, entry) in enumerate(needs_you)]
    steps += _own_steps(identity, index, today)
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
            step = _next_step(entry["type"], record, identity, index)
            if step:
                rank = FLAG_RANK.get((entry["type"], record["kind"]), FOLLOW_THROUGH)
                steps.append((rank, 0, (len(highlights),),
                              {"id": step[0], "label": ACTION_LABELS[step[0]], "target": step[1]}))
        flagged = {record["id"] for record, _ in found}
        for record in _plain_items(entry["type"], identity, index, changes, told):
            if record["id"] in flagged or index.shadows_my_record(record):
                continue
            if record["id"] in acting and (entry["type"] == "what_changed" or record.get("data", {}).get("pattern")):
                continue  # already at the top
            flagged.add(record["id"])
            reason = None
            if entry["type"] == "what_changed":
                reason = changes.get(record["id"])
            elif record.get("data", {}).get("waiting_on"):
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
    action = min(steps, key=lambda s: s[:3])[3] if steps else None
    if action:
        subject = index.by_id[action["target"]]
        if subject["kind"] == "conflict":  # name the promise, not the finding about it
            subject = index.by_id.get((subject.get("about") or [None])[0], subject)
        action["about"] = subject["summary"]
    decisions_due = [h["record"] for h in highlights
                     if h["module"] == "decisions_due" and index.by_id[h["record"]]["status"] == "requested"]
    return {
        "identity": identity,
        "modules": modules,
        "highlights": [{k: h[k] for k in ("module", "record", "reason")} for h in highlights],
        "needs_you": [entry for _, entry in needs_you],
        "decisions_due": decisions_due,
        "action": action,
        "records_visible": len(visible),
        "records": {r["id"]: {"summary": r["summary"], "basis": r["basis"], "kind": r["kind"], "status": r["status"]}
                    for r in visible},
    }
