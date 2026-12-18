"""The senior engineering review's scenarios, rewritten as regression tests.

Each test names the review row it covers. They run outside the Acme story on
purpose, so passing them means the rules generalize.
"""

import json
import unittest

from core.detect import detect
from core.sharing import approve, propose
from core.views import build_view

from .org import REGISTRY, model, profile, rec, store

MODEL = model()


def run_detect(s, day=10, m=MODEL):
    return detect(s, day, m)


def alerted(alerts, record_id):
    return sorted({a["to"] for a in alerts if a["record"] == record_id})


class SharedIntelligence(unittest.TestCase):
    def shared_forecast(self, s):
        source = rec("forecast-eng", "forecast", "eng-1", "Engineering confirms day 18", basis="forecast",
                     status="confirmed", about=["work-portal"], updated_day=10,
                     data={"confirmed_day": 10, "full_delivery_day": 18}, audience="personal:eng-1")
        s[source["id"]] = source
        proposal = propose(source, "eng-1", "launch-org", "Engineering confirms full delivery on day 18", s, MODEL,
                           include_fields=["confirmed_day", "full_delivery_day"])
        return approve(proposal, "proj-1", {"launch-org": ["proj-1"]})["record"]

    def test_row1_shared_engineering_forecast_triggers_a_conflict(self):
        s = store(drop=["forecast-portal"])
        shared = self.shared_forecast(s)
        s[shared["id"]] = shared
        out, _ = run_detect(s)
        self.assertIn("day 18", out["conflict-commitment-a"]["summary"])

    def test_row11_approved_shared_forecast_is_processed_without_error(self):
        s = store(drop=["forecast-portal"])
        shared = self.shared_forecast(s)
        self.assertEqual(shared["data"]["full_delivery_day"], 18, "structured fields travel with the summary")
        s[shared["id"]] = shared
        run_detect(s)

    def test_row10_private_forecast_stays_private_in_shared_intelligence(self):
        private = rec("forecast-private", "forecast", "eng-1", "Private: confirmed day 18", basis="forecast",
                      status="confirmed", about=["work-portal"], updated_day=11,
                      data={"confirmed_day": 11, "full_delivery_day": 18}, audience="personal:eng-1")
        out, alerts = run_detect(store(extra=[private]))
        conflict = out["conflict-commitment-a"]
        self.assertNotIn("18", json.dumps(conflict))
        self.assertNotIn("forecast-private", json.dumps(conflict))
        self.assertIn("day 22", conflict["summary"], "the conflict rests on the shared sprint date instead")


class Responsibility(unittest.TestCase):
    def test_row2_hybrid_lead_gets_both_views(self):
        lead = profile("lead-1", ("build_in_iterations", []), ("coordinate_teams", ["objective-portal"]))
        s, _ = run_detect(store())
        types = [m["type"] for m in build_view("lead-1", lead, s, MODEL, REGISTRY)["modules"]]
        self.assertIn("agile_board", types)
        self.assertIn("dependency_map", types)

    def test_row3_two_product_managers_get_actions_for_their_own_scope(self):
        s, _ = run_detect(store())
        portal = build_view("prod-1", profile("prod-1", ("own_customer_problems", ["objective-portal"])), s, MODEL, REGISTRY)
        payroll = build_view("prod-2", profile("prod-2", ("own_customer_problems", ["objective-payroll"])), s, MODEL, REGISTRY)
        self.assertEqual(portal["action"]["id"], "compare_smaller_first_release_with_delay")
        self.assertNotIn("work-portal", [h["record"] for h in payroll["highlights"]])
        self.assertNotEqual((payroll["action"] or {}).get("id"), "compare_smaller_first_release_with_delay")

    def test_row8_unrelated_project_is_not_flagged_by_another_projects_risk(self):
        s, _ = run_detect(store())
        both = profile("proj-1", ("coordinate_teams", ["objective-portal", "objective-payroll"]))
        flagged = [h["record"] for h in build_view("proj-1", both, s, MODEL, REGISTRY)["highlights"]]
        self.assertIn("metric-portal", flagged)
        self.assertNotIn("metric-payroll", flagged)


class Propagation(unittest.TestCase):
    def test_row4_delay_several_steps_away_reaches_the_commitment(self):
        extra = [
            rec("commitment-b", "commitment", "account-owner-3", "API access for customer B by day 14",
                basis="promise", due_day=14, depends_on=["work-api"], supports=["objective-portal"]),
            rec("work-api", "work_item", "eng-1", "Public API", status="in_sprint",
                depends_on=["work-infra"], data={"sprint_end_day": 10}),
            rec("work-infra", "work_item", "eng-2", "Infrastructure upgrade", status="in_sprint",
                data={"sprint_end_day": 25}),
        ]
        out, alerts = run_detect(store(extra=extra))
        self.assertIn("conflict-commitment-b", out)
        self.assertIn("eng-2", alerted(alerts, "conflict-commitment-b"))

    def test_row5_two_teams_blocking_one_commitment_are_both_alerted(self):
        extra = [
            rec("commitment-c", "commitment", "account-owner-3", "Launch for customer C by day 14",
                basis="promise", due_day=14, depends_on=["work-x", "work-y"]),
            rec("work-x", "work_item", "eng-1", "Front end", status="in_sprint", data={"sprint_end_day": 20}),
            rec("work-y", "work_item", "eng-2", "Back end", status="in_sprint", data={"sprint_end_day": 21}),
        ]
        out, alerts = run_detect(store(extra=extra))
        self.assertEqual(alerted(alerts, "conflict-commitment-c"), ["account-owner-3", "eng-1", "eng-2"])
        self.assertEqual(sorted(out["conflict-commitment-c"]["data"]["blocking"]), ["work-x", "work-y"])

    def decision(self, depends_on, evidence=()):
        return rec("decision-d", "decision", "sponsor-1", "Approved: pilot first", basis="decision",
                   status="awaiting_customer_confirmation", depends_on=list(depends_on), evidence=list(evidence),
                   data={"approved_option": "pilot", "approved_day": 11, "requested_by": "proj-1"})

    def test_row6_one_decision_affects_two_customer_commitments(self):
        second = rec("commitment-e", "commitment", "account-owner-3", "Sign-in for customer E by day 15",
                     basis="promise", due_day=15, depends_on=["work-portal"])
        out, _ = run_detect(store(extra=[second, self.decision(["commitment-a", "commitment-e"])]))
        self.assertEqual(out["followup-decision-d-commitment-a"]["owner"], "account-owner-2")
        self.assertEqual(out["followup-decision-d-commitment-e"]["owner"], "account-owner-3")

    def test_row7_executive_approval_reaches_the_engineer(self):
        proposal = rec("proposal-p", "proposal", "prod-1", "Pilot sign-in first", basis="proposal",
                       status="proposed", depends_on=["work-portal"])
        s, alerts = run_detect(store(extra=[proposal, self.decision(["commitment-a"], ["proposal-p"])]))
        self.assertEqual(s["proposal-p"]["status"], "proposed", "nobody edited the proposal")
        engineer = build_view("eng-1", profile("eng-1", ("build_in_iterations", [])), s, MODEL, REGISTRY)
        self.assertIn({"module": "what_changed", "record": "proposal-p", "reason": "Approved scope change."},
                      engineer["highlights"])


class Reconciliation(unittest.TestCase):
    def test_row9_newer_forecast_supersedes_an_older_one(self):
        old = rec("forecast-old", "forecast", "eng-1", "Day 18", basis="forecast", status="confirmed",
                  about=["work-portal"], updated_day=10, data={"full_delivery_day": 18})
        new = rec("forecast-new", "forecast", "eng-1", "Day 13", basis="forecast", status="confirmed",
                  about=["work-portal"], updated_day=12, data={"full_delivery_day": 13})
        out, _ = run_detect(store(extra=[old, new], drop=["forecast-portal"]), day=12)
        self.assertNotEqual(out.get("conflict-commitment-a", {}).get("status", "none"), "open")


if __name__ == "__main__":
    unittest.main()
