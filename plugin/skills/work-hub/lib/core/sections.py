"""The sections of a workspace. Each one is defined in a single block here.

A section says what it flags, what it lists below that, and what step a flagged
item asks for. Its name on the page, its words for "nothing here" and who gets
it are its entry in modules/registry.json. To add a section, write one class
and one entry. A test fails if either is missing.

The rules read record kinds, links and statuses, never company names or ticket
numbers.
"""

from __future__ import annotations

from datetime import date, timedelta

from .graph import depends_closure, latest_forecast
from .risk import deadline, describe, finish_phrase
from .status import is_decided, is_live, is_promise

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

# The section that lists each type of work. Work without its section in the
# layout is listed under my_next_actions, so nothing the person owns is hidden.
HOME = {"review": "review_inbox", "request": "intake_queue", "incident": "intake_queue"}


def due_key(record):
    return (record.get("due_date") or "9999-99-99", record.get("due_day", 10**6), record["id"])


def home(record):
    return HOME.get(record.get("data", {}).get("type"), "agile_board")


def waiting_on(record):
    return record.get("data", {}).get("waiting_on")


def open_proposal(index, work_id):
    """An undecided proposal that depends on this work. The viewer's own comes first."""
    found = [r for r in index.of_kind("proposal")
             if is_live(r) and r["id"] not in index.approved
             and work_id in depends_closure(index.by_id, r["id"])]
    return min(found, key=lambda r: (r["owner"] != index.identity, r["id"]), default=None)


def proposal_step(index, work_id):
    """The step once somebody has proposed a plan for this work, or None."""
    proposal = open_proposal(index, work_id)
    if proposal is None:
        return None
    own = proposal["owner"] == index.identity
    return AT_RISK, "follow_proposal_to_decision" if own else "review_open_proposal", proposal["id"]


SECTIONS = {}


class Section:
    """What every section does unless it says otherwise: flag nothing and list nothing."""

    name = None
    links = True  # show linked records under each item

    def __init_subclass__(cls):
        SECTIONS[cls.name] = cls()

    def flags(self, index) -> list:
        """[(record, reason)] shown first and marked."""
        return []

    def lists(self, index) -> list:
        """Ordinary contents, below anything flagged."""
        return []

    def reason(self, record, index):
        """The words after a listed record."""
        if waiting_on(record):
            return f"Waiting on {waiting_on(record)}."
        return f"Due {record['due_date']}." if record.get("due_date") else None

    def step(self, record, index):
        """(rank, action id, the record it works on) for a flagged item, or None.

        The flag stays up while the problem is open, but the step moves on:
        nobody is asked to confirm a confirmed date, weigh options they have
        already proposed, or draft a decision request that has already been
        sent. Only visible records count, so a step never hints at one the
        viewer can't read.
        """
        return None


class _OwnWork(Section):
    """A person's own open work of one type."""

    name = "_own_work"

    def lists(self, index):
        return sorted((r for r in index.records if r["owner"] == index.identity and is_live(r)
                       and r["kind"] == "work_item" and home(r) == self.name), key=due_key)


del SECTIONS["_own_work"]


class AgileBoard(_OwnWork):
    name = "agile_board"

    def flags(self, index):
        out = []
        # Read the conflict detection wrote, so the flag can't disagree with it.
        for conflict in index.open_conflicts():
            due = conflict.get("data", {}).get("deadline")
            for detail in conflict.get("data", {}).get("blocking_detail", []):
                work = index.by_id.get(detail["work"])
                if work is None or work["kind"] != "work_item" or work["owner"] != index.identity or due is None:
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
                    and work["owner"] == index.identity and work["id"] not in flagged:
                flagged.add(work["id"])
                out.append((work, f"Needed by {describe(data['needed_by'])} for work that depends on it. "
                                  f"Contact {data['contact']}."))
        return out

    def step(self, record, index):
        # Confirming a date works on the forecast.
        forecast = latest_forecast(index.by_id, record["id"])
        target = record["id"] if forecast is None else forecast["id"]
        if forecast is None or forecast["status"] != "confirmed":
            return AT_RISK, "confirm_earliest_feasible_date_or_request_help", target
        return proposal_step(index, record["id"]) or (AT_RISK, "offer_partial_delivery_or_request_help", target)


class ReviewInbox(_OwnWork):
    name = "review_inbox"


class IntakeQueue(_OwnWork):
    name = "intake_queue"


class RecurringChecklist(Section):
    name = "recurring_checklist"

    def lists(self, index):
        return [{"id": None, "summary": r["summary"], "basis": None, "cadence": r["cadence"]}
                for r in (index.profile or {}).get("routines", [])]

    def reason(self, record, index):
        return record["cadence"].replace("_", " ").capitalize() + "."


class Roadmap(Section):
    name = "roadmap"

    def flags(self, index):
        out = []
        for commitment_id, late in sorted(index.at_risk_commitments().items()):
            commitment = index.by_id[commitment_id]
            if not index.in_scope(commitment, self.name):
                continue
            for ref in commitment.get("depends_on", []):
                # Only what makes the promise late, directly or further down. Finished work isn't at risk.
                if ref in index.by_id and ({ref} | depends_closure(index.by_id, ref)) & late:
                    out.append((index.by_id[ref], "Launch feature is at risk."))
            out.append((commitment, f"Linked customer need, due {describe(deadline(commitment))}."))
        for proposal in index.of_kind("proposal"):
            if proposal["owner"] == index.identity and proposal["id"] in index.approved and index.in_scope(proposal, self.name):
                out.append((proposal, "Split release."))
        return out

    def lists(self, index):
        return [r for r in index.of_kind("work_item") + index.of_kind("proposal") if index.in_scope(r, self.name, flag=False)]

    def step(self, record, index):
        if record["kind"] == "proposal":
            return FOLLOW_THROUGH, "plan_split_release", record["id"]
        if record["kind"] == "work_item":
            return proposal_step(index, record["id"]) or (AT_RISK, "compare_smaller_first_release_with_delay", record["id"])
        return None


class Today(Section):
    name = "ondatrace_today"

    def flags(self, index):
        out = []
        # Only the objectives an at-risk commitment directly supports. Walking further up
        # would tie unrelated plans together through a shared parent objective.
        risky = set()
        for commitment in (index.by_id[c] for c in index.at_risk_commitments()):
            if index.in_scope(commitment, self.name):
                risky |= {commitment["id"]} | set(commitment.get("supports", []))
        for metric in index.of_kind("metric"):
            related = set(metric.get("supports", [])) | set(metric.get("about", []))
            if metric["status"] == "green" and index.in_scope(metric, self.name) and related & risky:
                out.append((metric, "Plan is green while the evidence conflicts."))
        return out


class DependencyMap(Section):
    name = "dependency_map"

    def flags(self, index):
        out = []
        for conflict in index.open_conflicts():
            # Forecasts are evidence. Route the question by the promise at risk.
            about = [index.by_id[r] for r in conflict.get("about", [])
                     if r in index.by_id and is_promise(index.by_id[r])]
            if conflict.get("data", {}).get("question") and any(index.in_scope(r, self.name) for r in about):
                out.append((conflict, "Open conflict with an owner and a question."))
        return out

    def lists(self, index):
        findings = [r for r in index.records if r.get("data", {}).get("pattern") and r["status"] == "open"
                    and r["owner"] != index.identity and index.in_scope(r, self.name, flag=False)]
        return [r for r in index.of_kind("commitment")
                if r.get("depends_on") and index.in_scope(r, self.name, flag=False)] + findings

    def step(self, record, index):
        about = set(record.get("about", []))
        requested = sorted((r for r in index.of_kind("decision") if r["status"] == "requested"
                            and about & set(r.get("depends_on", []))), key=lambda r: r["id"])
        if not requested:
            return AT_RISK, "verify_forecast_find_owner_draft_decision_request", record["id"]
        mine = requested[0]["owner"] == index.identity
        return (AT_RISK, "approve_within_delegated_authority_or_request_another_option" if mine
                else "follow_up_on_decision_request", requested[0]["id"])


class DecisionLog(Section):
    name = "decision_log"

    def lists(self, index):
        return [r for r in index.of_kind("decision") if index.in_scope(r, self.name, flag=False)]


class StatusDraft(Section):
    """A status update for the person to check and send themselves.

    Every line comes from one record and says where it stands in the record's
    own terms: a promise, a plan, a forecast or a confirmed date. It never calls
    anything "on track", because no record says that. A record appears once,
    under the first heading that fits. Notes and sources marked
    no_redistribute stay out.
    """

    name = "status_draft"
    links = False
    AT_RISK, DECISIONS, FINISHED, NEXT, WAITING, CHECK = HEADINGS = (
        "At risk", "Decisions needed", "Finished", "Coming up", "Waiting on others", "Check before sending")
    PERIOD = 7  # days back for finished work, unless the person picks a date
    AHEAD = 14  # days ahead for upcoming work

    def lists(self, index):
        out = []
        for heading, record, words in self.entries(index):
            # A promise at risk is explained at the top of the page already.
            out.append(dict(record, words=f"{heading}." if heading == self.AT_RISK else f"{heading}. {words}"))
        return out

    def reason(self, record, index):
        return record["words"]

    def promises(self, index) -> list:
        """The open promises this draft covers."""
        return [r for r in self._covered(index) if is_promise(r) and is_live(r) and not waiting_on(r)]

    def _covered(self, index):
        """My work, what it depends on, and what my responsibilities name, plus follow-ups to those decisions."""
        whole_team = index.for_team and not index.scope
        upstream = index.upstream_of_mine()
        covered = {r["id"] for r in index.records
                   if whole_team or r["id"] in upstream or index.in_scope(r, self.name, flag=False)}
        covered |= {r["id"] for r in index.of_kind("followup") if covered & set(r.get("depends_on", []))}
        return sorted((r for r in index.records if r["id"] in covered and not index.shadows_my_record(r)
                       and not r.get("data", {}).get("no_redistribute")), key=due_key)

    def entries(self, index, since=None) -> list:
        """[(heading, record, words)] in the order they're read."""
        today = index.today
        since = since or (today and (date.fromisoformat(today) - timedelta(days=self.PERIOD)).isoformat())
        ahead = today and (date.fromisoformat(today) + timedelta(days=self.AHEAD)).isoformat()
        whose = lambda r: "" if r["owner"] == index.identity else f" Owner: {r['owner']}."
        why = {ref: c for c in index.open_conflicts() for ref in c.get("about", [])}
        risky = index.at_risk_commitments()
        covered, found = self._covered(index), []
        for record in covered:
            due = record.get("due_date")
            if not is_live(record) or waiting_on(record) or not (is_promise(record) or record["kind"] in ("work_item", "followup")):
                continue
            if is_promise(record) and record["id"] in risky:
                conflict = why[record["id"]]
                question = conflict.get("data", {}).get("question")
                found.append((self.AT_RISK, record, f"{conflict['summary']}.{whose(record)}" + (f" To settle: {question}" if question else "")))
            elif due and today and due < today:
                words = f"Promised for {due} and not finished." if is_promise(record) else f"Was due {due}."
                found.append((self.AT_RISK, record, words + whose(record)))
        for record in covered:
            if record["kind"] != "decision":
                continue
            due = record.get("data", {}).get("deadline_day", record.get("due_date", record.get("due_day")))
            if record["status"] == "requested":
                found.append((self.DECISIONS, record, ("No date set." if due is None else f"Needed by {describe(due)}.") + whose(record)))
            elif record["status"] == "awaiting_customer_confirmation":
                found.append((self.DECISIONS, record, "Approved, waiting for the customer to confirm."))
        if today:
            for record in covered:
                if (record["kind"] in ("work_item", "commitment", "followup", "decision") and not is_live(record)
                        and record["status"] != "awaiting_customer_confirmation" and since <= record.get("updated_date", "") <= today):
                    found.append((self.FINISHED, record, f"{record['status'].replace('_', ' ').capitalize()} {record['updated_date']}."))
        for record in covered:
            when, words = self._when(index, record)
            if is_live(record) and not waiting_on(record) and when is not None and (isinstance(when, int) or not today or when <= ahead):
                found.append((self.NEXT, record, words + whose(record)))
        for record in covered:
            if is_live(record) and waiting_on(record):
                found.append((self.WAITING, record, Section.reason(self, record, index)))
        found += [(self.CHECK, metric, reason) for metric, reason in SECTIONS["ondatrace_today"].flags(index)]
        found += [(self.CHECK, record, "No date yet.") for record in self.promises(index) if deadline(record) is None]
        seen, out = set(), []
        for entry in found:
            if entry[1]["id"] not in seen:
                seen.add(entry[1]["id"])
                out.append(entry)
        return out

    @staticmethod
    def _when(index, record):
        """(date, how sure it is). A forecast is never worded as a promise."""
        if is_promise(record) or record["kind"] == "followup":
            due = deadline(record)
            return due, f"{'Promised for' if is_promise(record) else 'Due'} {describe(due)}."
        if record["kind"] != "work_item":
            return None, ""
        forecast = latest_forecast(index.by_id, record["id"])
        expected = forecast and forecast.get("data", {}).get("full_delivery_date")
        if expected:
            sure = f"Confirmed for {expected}." if forecast["status"] == "confirmed" else f"Expected {expected}, not confirmed."
            return expected, sure
        if record.get("due_date"):
            return record["due_date"], f"Due {record['due_date']}."
        planned = record.get("data", {}).get("sprint_end_date")
        return planned, f"Planned to finish {planned}."


class DecisionsDue(Section):
    name = "decisions_due"

    def flags(self, index):
        out = []
        for decision in index.of_kind("decision"):
            if decision["owner"] != index.identity:
                continue
            data = decision.get("data", {})
            if decision["status"] == "requested" and data.get("escalated"):
                due = data.get("deadline_day", decision.get("due_date", decision.get("due_day")))
                out.append((decision, "Escalated. " + (f"Decision needed by {describe(due)}." if due is not None
                                                       else "Decision needed.")))
            elif decision["status"] == "awaiting_customer_confirmation":
                out.append((decision, "Awaiting customer confirmation."))
        return out

    def lists(self, index):
        return [r for r in index.of_kind("decision") if r["owner"] == index.identity and r["status"] == "requested"]

    def step(self, record, index):
        if record["status"] != "requested":
            return None
        return DECIDE, "approve_within_delegated_authority_or_request_another_option", record["id"]


class KpiExceptions(Section):
    name = "kpi_exceptions"

    def lists(self, index):
        return [r for r in index.of_kind("metric") if r["status"] in ("red", "amber") and index.in_scope(r, self.name, flag=False)]


class WhatChanged(Section):
    name = "what_changed"

    def flags(self, index):
        out = []
        covered = set()
        for proposal in index.of_kind("proposal"):
            if proposal["owner"] != index.identity and proposal["id"] in index.approved \
                    and index.depends_on_mine(proposal["id"]):
                out.append((proposal, "Approved scope change."))
                covered.add(index.approved[proposal["id"]])
        for decision in index.of_kind("decision"):
            if decision["id"] in covered or decision["owner"] == index.identity:
                continue
            if is_decided(decision) and decision.get("data", {}).get("approved_option") \
                    and index.depends_on_mine(decision["id"]):
                out.append((decision, "An approved decision changes the plan for your work."))
        return out

    def lists(self, index):
        upstream = index.upstream_of_mine() if index.changes else set()
        return [r for r in index.records if r["id"] in index.told or (r["id"] in index.changes and (
            r["id"] in upstream or index.in_scope(r, self.name, flag=False)))]

    def reason(self, record, index):
        return index.changes.get(record["id"])

    def step(self, record, index):
        return (FOLLOW_THROUGH, "acknowledge_scope_change", record["id"]) if record["kind"] == "proposal" else None


class MyNextActions(Section):
    name = "my_next_actions"

    def lists(self, index):
        own = sorted((r for r in index.records if r["owner"] == index.identity and is_live(r) and not waiting_on(r) and (
            r["kind"] in ("followup", "commitment")
            or (r["kind"] == "work_item" and home(r) not in index.layout)
            or (r["kind"] == "decision" and r["status"] == "requested" and "decisions_due" not in index.layout))),
            key=due_key)
        # Findings from the detector library that this person owns, worst kinds first.
        rank = {"conflict": 0, "risk": 1, "observation": 2}
        found = sorted((r for r in index.records if r.get("data", {}).get("pattern") and r["owner"] == index.identity
                        and r["status"] == "open"), key=lambda r: (rank.get(r["kind"], 3), r["id"]))
        return own + found


class WaitingOnOthers(Section):
    name = "waiting_on_others"

    def flags(self, index):
        out = []
        for followup in index.of_kind("followup"):
            if not is_live(followup) or followup["owner"] == index.identity:
                continue
            for ref in followup.get("depends_on", []):
                decision = index.by_id.get(ref)
                if decision and decision.get("data", {}).get("requested_by") == index.identity:
                    out.append((followup, "Customer follow-up."))
        return out

    def lists(self, index):
        return sorted((r for r in index.records if waiting_on(r) and is_live(r)
                       and index.in_scope(r, self.name, flag=False)), key=due_key)

    def step(self, record, index):
        return FOLLOW_THROUGH, "track_customer_follow_up", record["id"]
