"""Regression tests for findings from the code review of the first fix round.

Each test reproduces a case a reviewer found by hand.
"""

import unittest

from core.access import covers
from core.contracts import ContractError, write_record
from core.detect import detect
from core.graph import shared_subset
from core.sharing import propose
from core.views import build_view

from .org import REGISTRY, model, profile, rec, store

MODEL = model()


def decision(id="decision-d", audience="launch-org", depends_on=("commitment-a",), evidence=(), status="awaiting_customer_confirmation"):
    return rec(id, "decision", "sponsor-1", "Approved: pilot first", basis="decision", status=status,
               audience=audience, depends_on=list(depends_on), evidence=list(evidence),
               data={"approved_option": "pilot", "approved_day": 11, "requested_by": "proj-1"})


class PrivateRecordsStayOut(unittest.TestCase):
    def test_a_private_decision_does_not_address_a_shared_conflict(self):
        out, alerts = detect(store(extra=[decision(audience="personal:sponsor-1")]), 10, MODEL)
        conflict = out["conflict-commitment-a"]
        self.assertEqual(conflict["status"], "open")
        self.assertNotIn("decision-d", str(conflict))
        self.assertIn("eng-1", [a["to"] for a in alerts if a["record"] == "conflict-commitment-a"])

    def test_no_follow_up_when_the_decision_audience_cannot_see_the_commitment(self):
        private_promise = rec("commitment-p", "commitment", "account-owner-2", "Private promise", basis="promise",
                              due_day=14, audience="personal:account-owner-2")
        out, _ = detect(store(extra=[private_promise, decision(depends_on=["commitment-p"])]), 10, MODEL)
        self.assertNotIn("followup-decision-d-commitment-p", out)

    def test_closure_does_not_copy_a_response_across_audiences(self):
        private_promise = rec("commitment-p", "commitment", "account-owner-2", "Private promise", basis="promise",
                              due_day=14, audience="personal:account-owner-2", evidence=["decision-d"],
                              data={"customer_response": "declined"})
        out, _ = detect(store(extra=[private_promise, decision(depends_on=["commitment-p"])]), 10, MODEL)
        self.assertNotIn("customer_response", out["decision-d"]["data"])

    def test_unknown_audience_covers_nothing(self):
        self.assertFalse(covers("personal:nobody", "launch-org", MODEL))
        self.assertEqual(shared_subset(store(), "personal:nobody", MODEL), {})

    def test_structured_fields_stay_behind_unless_named(self):
        s = store()
        bare = propose(s["work-portal"], "eng-1", "launch-org", "Portal work", s, MODEL)
        self.assertNotIn("data", bare["record"])
        named = propose(s["work-portal"], "eng-1", "launch-org", "Portal work", s, MODEL, include_fields=["sprint_end_day"])
        self.assertEqual(named["record"]["data"], {"sprint_end_day": 22})
        with self.assertRaisesRegex(ContractError, "no field named waiting_on"):
            propose(s["work-portal"], "eng-1", "launch-org", "Portal work", s, MODEL, include_fields=["waiting_on"])


class Propagation(unittest.TestCase):
    def test_a_promise_that_depends_on_another_promise_reaches_the_late_work(self):
        extra = [
            rec("commitment-impl", "commitment", "account-owner-3", "Implementation by day 14", basis="promise",
                due_day=14, depends_on=["commitment-x"]),
            rec("commitment-x", "commitment", "account-owner-2", "Feature by day 14", basis="promise",
                due_day=14, depends_on=["work-late"]),
            rec("work-late", "work_item", "eng-2", "Late work", status="in_sprint", data={"sprint_end_day": 30}),
        ]
        out, _ = detect(store(extra=extra), 10, MODEL)
        self.assertEqual(out["conflict-commitment-impl"]["data"]["blocking"], ["work-late"])

    def test_dependency_cycles_terminate(self):
        extra = [
            rec("commitment-c", "commitment", "account-owner-3", "C", basis="promise", due_day=14, depends_on=["w1"]),
            rec("w1", "work_item", "eng-1", "W1", depends_on=["w2"], data={"sprint_end_day": 10}),
            rec("w2", "work_item", "eng-2", "W2", depends_on=["w1"], data={"sprint_end_day": 20}),
        ]
        out, _ = detect(store(extra=extra), 10, MODEL)
        self.assertEqual(out["conflict-commitment-c"]["data"]["blocking"], ["w2"])

    def test_an_approved_decision_without_a_proposal_still_reaches_the_engineer(self):
        s, _ = detect(store(extra=[decision()]), 11, MODEL)
        engineer = build_view("eng-1", profile("eng-1", ("build_in_iterations", [])), s, MODEL, REGISTRY)
        self.assertIn({"module": "what_changed", "record": "decision-d",
                       "reason": "An approved decision changes the plan for your work."}, engineer["highlights"])

    def test_alerts_say_who_acts_and_who_just_needs_to_know(self):
        forecast = rec("forecast-c", "forecast", "lead-1", "Lead's estimate", basis="forecast", status="unconfirmed",
                       about=["work-portal"], updated_day=10)
        _, alerts = detect(store(extra=[forecast], drop=["forecast-portal"]), 10, MODEL)
        roles = {a["to"]: a["role"] for a in alerts if a["record"] == "conflict-commitment-a"}
        self.assertEqual(roles, {"account-owner-2": "act", "eng-1": "act", "lead-1": "inform"})


class Responsibility(unittest.TestCase):
    def test_a_shared_parent_objective_does_not_tie_unrelated_plans_together(self):
        records = store(extra=[rec("objective-co", "objective", "sponsor-1", "Company goal", basis="decision")])
        for oid in ("objective-portal", "objective-payroll"):
            records[oid]["supports"] = ["objective-co"]
        s, _ = detect(records, 10, MODEL)
        both = profile("proj-1", ("coordinate_teams", ["objective-portal", "objective-payroll"]))
        flagged = [h["record"] for h in build_view("proj-1", both, s, MODEL, REGISTRY)["highlights"]]
        self.assertIn("metric-portal", flagged)
        self.assertNotIn("metric-payroll", flagged)

    def test_date_based_commitments_render_on_the_roadmap(self):
        dated = rec("commitment-dated", "commitment", "account-owner-2", "Dated promise", basis="promise",
                    due_date="2027-02-10", depends_on=["work-dated"], supports=["objective-portal"])
        work = rec("work-dated", "work_item", "eng-1", "Dated work", data={"sprint_end_date": "2027-02-20"})
        s, _ = detect(store(extra=[dated, work]), 10, MODEL)
        view = build_view("prod-1", profile("prod-1", ("own_customer_problems", ["objective-portal"])), s, MODEL, REGISTRY)
        self.assertIn({"module": "roadmap", "record": "commitment-dated", "reason": "Linked customer need, due 2027-02-10."},
                      view["highlights"])


class Reconciliation(unittest.TestCase):
    def test_a_newer_later_forecast_reopens_the_conflict(self):
        early = rec("forecast-early", "forecast", "eng-1", "Day 12", basis="forecast", status="confirmed",
                    about=["work-portal"], updated_day=10, data={"full_delivery_day": 12})
        late = rec("forecast-late", "forecast", "eng-1", "Day 19", basis="forecast", status="confirmed",
                   about=["work-portal"], updated_day=12, data={"full_delivery_day": 19})
        calm, _ = detect(store(extra=[early], drop=["forecast-portal"]), 10, MODEL)
        self.assertNotIn("conflict-commitment-a", calm)
        calm["forecast-late"] = late
        out, _ = detect(calm, 12, MODEL)
        self.assertEqual(out["conflict-commitment-a"]["status"], "open")
        self.assertIn("day 19", out["conflict-commitment-a"]["summary"])


class Writes(unittest.TestCase):
    def test_writing_the_same_record_twice_changes_nothing(self):
        s = store()
        s, first = write_record(s, dict(s["work-portal"], status="done"), MODEL)
        self.assertEqual(first["version"], 2)
        s, second = write_record(s, dict(s["work-portal"], status="done"), MODEL)
        self.assertIsNone(second)
        self.assertEqual(s["work-portal"]["version"], 2)

    def test_a_stale_base_version_is_refused(self):
        s, _ = write_record(store(), dict(store()["work-portal"], status="done"), MODEL)
        with self.assertRaises(ContractError):
            write_record(s, dict(s["work-portal"], status="blocked"), MODEL, base_version=1)


if __name__ == "__main__":
    unittest.main()


class SecondReviewRound(unittest.TestCase):
    def test_the_shared_pipeline_refuses_stale_writes_and_ignores_repeats(self):
        from core.pipeline import apply
        s = store()
        done = dict(s["work-portal"], status="done")
        s, created, _ = apply(s, [(done, 1)], 10, MODEL, detection=False)
        self.assertEqual(s["work-portal"]["version"], 2)
        s, _, _ = apply(s, [(done, 2)], 10, MODEL, detection=False)
        self.assertEqual(s["work-portal"]["version"], 2, "an identical write on the current version changes nothing")
        with self.assertRaises(ContractError):
            apply(s, [(done, 1)], 10, MODEL, detection=False)

    def test_follow_ups_named_the_old_way_are_adopted_not_duplicated(self):
        legacy = rec("followup-decision-d", "followup", "account-owner-2", "Old-style follow-up", basis="decision",
                     status="open", depends_on=["decision-d"])
        out, _ = detect(store(extra=[decision(), legacy]), 11, MODEL)
        self.assertNotIn("followup-decision-d-commitment-a", out)
        self.assertEqual(out["followup-decision-d"]["status"], "open")

    def test_only_the_publisher_lists_pending_proposals(self):
        from core.workspace import MemoryTeam
        team = MemoryTeam("launch-org", ["eng-1", "proj-1"], publisher="proj-1")
        self.assertEqual(team.pending("proj-1"), [])
        with self.assertRaisesRegex(ContractError, "only proj-1 reviews"):
            team.pending("eng-1")

    def test_finish_wording_lives_in_one_place(self):
        from core.risk import finish_phrase
        self.assertEqual(finish_phrase(22, False), "Sprint ends day 22")
        self.assertEqual(finish_phrase("2027-02-20", False), "Planned to finish 2027-02-20")
        self.assertEqual(finish_phrase(18, True), "Confirmed for day 18")
