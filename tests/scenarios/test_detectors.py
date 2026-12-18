"""The detector library: one test per pattern, plus the framework's guarantees."""

import copy
import unittest

from core.detect import detect
from core.detectors import audience_for, patterns
from core.organization import Organization

from .org import model, rec, store

MODEL = model()


def run(extra=(), drop=(), detectors=None, day=10, org=None, records=None):
    s = store(records=records, extra=extra, drop=drop)
    return detect(s, day, MODEL, org=org, detectors=detectors)


def findings(s, name):
    return sorted((r for r in s.values() if r.get("data", {}).get("pattern") == name), key=lambda r: r["id"])


def work(id, owner, summary=None, status="in_sprint", **data_and_fields):
    fields = {k: data_and_fields.pop(k) for k in ("depends_on", "supports", "updated_day", "audience") if k in data_and_fields}
    return rec(id, "work_item", owner, summary or id, status=status, data=data_and_fields, **fields)


class Patterns(unittest.TestCase):
    def test_resource_contention(self):
        s, alerts = run([work("w-a", "eng-1", resource="analyst-1", start_day=10, end_day=20, allocation=60),
                         work("w-b", "prod-2", resource="analyst-1", start_day=15, end_day=25, allocation=60),
                         work("w-c", "eng-2", resource="analyst-1", start_day=30, end_day=40)])
        [f] = findings(s, "resource-contention")
        self.assertEqual(f["data"]["work"], ["w-a", "w-b"])
        self.assertEqual(f["data"]["total_allocation"], 120)
        self.assertEqual(sorted(a["to"] for a in alerts if a["record"] == f["id"]), ["eng-1", "prod-2"])

    def test_no_contention_under_full_allocation(self):
        s, _ = run([work("w-a", "eng-1", resource="analyst-1", start_day=10, end_day=20, allocation=50),
                    work("w-b", "prod-2", resource="analyst-1", start_day=15, end_day=25, allocation=50)])
        self.assertEqual(findings(s, "resource-contention"), [])

    def test_decision_contradiction(self):
        a = rec("decision-x", "decision", "sponsor-1", "Keep SSO in v1", basis="decision", status="approved",
                data={"sets": {"scope:sso": "included"}})
        b = rec("decision-y", "decision", "prod-2", "Cut SSO from v1", basis="decision", status="approved",
                data={"sets": {"scope:sso": "excluded"}})
        s, _ = run([a, b])
        [f] = findings(s, "decision-contradiction")
        self.assertEqual(f["kind"], "conflict")
        self.assertIn("excluded versus included", f["summary"])
        self.assertEqual(sorted(f["about"]), ["decision-x", "decision-y"])

    def test_scope_discrepancy(self):
        records = store()
        records["work-portal"]["status"] = "descoped"
        s, _ = detect(records, 10, MODEL)
        [f] = findings(s, "scope-discrepancy")
        self.assertEqual(f["owner"], "account-owner-2")
        self.assertIn("descoped", f["summary"])

    def test_strategic_misalignment(self):
        records = store()
        records["objective-payroll"]["status"] = "retired"
        s, _ = detect(records, 10, MODEL)
        self.assertEqual([f["id"] for f in findings(s, "strategic-misalignment")], ["strategic-misalignment-work-payroll"])

    def test_ownership_gap_needs_an_organization_and_goes_to_the_manager(self):
        o = Organization([{"from": "eng-1", "type": "reports_to", "to": "lead-1", "audience": "all", "verified": True}],
                         MODEL, people_status={"eng-1": "left"})
        s, alerts = run(org=o)
        gaps = findings(s, "ownership-gap")
        self.assertIn("ownership-gap-work-portal", [f["id"] for f in gaps])
        self.assertIn(("lead-1", "act"), {(a["to"], a["role"]) for a in alerts if a["record"] == "ownership-gap-work-portal"})
        self.assertEqual(findings(run()[0], "ownership-gap"), [])

    def test_handoff_failure(self):
        s, _ = run([work("w-up", "eng-1", "Data export", status="done", updated_day=8),
                    work("w-down", "prod-2", "Load export into payroll", status="blocked", depends_on=["w-up"], updated_day=5)])
        [f] = findings(s, "handoff-failure")
        self.assertEqual(f["owner"], "prod-2")

    def test_stale_assumption(self):
        case = rec("business-case", "note", "prod-1", "Business case", status="draft",
                   data={"based_on": {"id": "forecast-portal", "version": 1}})
        records = store(extra=[case])
        records["forecast-portal"]["version"] = 3
        s, _ = detect(records, 10, MODEL)
        [f] = findings(s, "stale-assumption")
        self.assertIn("version 1", f["summary"])

    def test_duplicate_work(self):
        s, _ = run([work("w-1", "eng-1", "Expense report export"), work("w-2", "eng-2", "Export of expense reports")])
        self.assertEqual([f["id"] for f in findings(s, "duplicate-work")], ["duplicate-work-w-1-w-2"])

    def test_people_can_mark_work_as_not_duplicate(self):
        s, _ = run([work("w-1", "eng-1", "Expense report export", not_same_as=["w-2"]),
                    work("w-2", "eng-2", "Export of expense reports")])
        self.assertEqual(findings(s, "duplicate-work"), [])

    def test_financial_exposure_adds_up_every_promise_one_delay_threatens(self):
        records = store(extra=[rec("commitment-e", "commitment", "account-owner-3", "Second customer", basis="promise",
                                   due_day=14, depends_on=["work-portal"], data={"value": 300000})])
        records["commitment-a"]["data"] = {"value": 200000}
        s, _ = detect(records, 10, MODEL)
        [f] = findings(s, "financial-exposure")
        self.assertEqual(f["data"]["total_value"], 500000)
        self.assertEqual(f["data"]["commitments"], ["commitment-a", "commitment-e"])

    def test_opportunity(self):
        s, _ = run([work("w-export", "eng-2", "CSV export service", status="done", capabilities=["bulk-export"]),
                    rec("risk-payroll", "risk", "prod-2", "Payroll can't move data in bulk", data={"needs": ["bulk-export"]})])
        [f] = findings(s, "opportunity")
        self.assertEqual(f["owner"], "prod-2")

    def test_precedent(self):
        past_promise = rec("commitment-old", "commitment", "account-owner-2", "Portal sign-in for customer Z by day 30",
                           basis="promise", status="fulfilled", due_day=30)
        old = rec("conflict-old", "conflict", "account-owner-2", "Commitment due day 30 may not hold",
                  basis="inference", status="resolved", about=["commitment-old"], data={"question": "?"})
        s, _ = run([past_promise, old])
        [f] = findings(s, "precedent")
        self.assertEqual(f["data"]["past"], "conflict-old")


class InTheHub(unittest.TestCase):
    def test_findings_show_up_in_their_owners_next_actions(self):
        from core.views import build_view
        from .org import REGISTRY, profile
        s, _ = run([work("w-a", "eng-1", resource="analyst-1", start_day=10, end_day=20),
                    work("w-b", "prod-2", resource="analyst-1", start_day=15, end_day=25)])
        view = build_view("eng-1", profile("eng-1", ("build_in_iterations", [])), s, MODEL, REGISTRY)
        nexts = next(m for m in view["modules"] if m["type"] == "my_next_actions")
        self.assertIn("resource-contention-analyst-1", [i["record"] for i in nexts["items"]])


class Framework(unittest.TestCase):
    def test_findings_resolve_when_the_condition_goes_away(self):
        s, _ = run([work("w-1", "eng-1", "Expense report export"), work("w-2", "eng-2", "Export of expense reports")])
        s["w-2"] = dict(s["w-2"], status="cancelled", version=s["w-2"]["version"] + 1)
        s, _ = detect(s, 11, MODEL)
        self.assertEqual(findings(s, "duplicate-work")[0]["status"], "resolved")

    def test_rerunning_writes_nothing_and_alerts_nobody(self):
        s, _ = run([work("w-1", "eng-1", "Expense report export"), work("w-2", "eng-2", "Export of expense reports")])
        again, alerts = detect(copy.deepcopy(s), 12, MODEL)
        self.assertEqual(again, s)
        self.assertEqual(alerts, [])

    def test_a_finding_is_shown_only_to_people_who_can_read_every_input(self):
        private = work("w-1", "eng-1", "Expense report export", audience="personal:eng-1")
        shared = work("w-2", "eng-2", "Export of expense reports")
        s, _ = run([private, shared])
        [f] = findings(s, "duplicate-work")
        self.assertEqual(f["audience"], "personal:eng-1", "only eng-1 can read both")

    def test_no_finding_when_no_one_can_read_every_input(self):
        a = work("w-1", "eng-1", "Expense report export", audience="personal:eng-1")
        b = work("w-2", "eng-2", "Export of expense reports", audience="personal:eng-2")
        s, _ = run([a, b])
        self.assertEqual(findings(s, "duplicate-work"), [])

    def test_audience_for_picks_the_narrowest_covered_audience(self):
        s = store()
        self.assertEqual(audience_for([s["work-portal"], s["commitment-a"]], MODEL), "launch-org")
        self.assertIsNone(audience_for([dict(s["work-portal"], audience="personal:eng-1"),
                                        dict(s["commitment-a"], audience="personal:prod-1")], MODEL))

    def test_every_built_in_detector_is_registered(self):
        names = {d.pattern for d in patterns.ALL}
        self.assertEqual(len(names), len(patterns.ALL))
        self.assertEqual(names, {"resource-contention", "decision-contradiction", "scope-discrepancy",
                                 "strategic-misalignment", "ownership-gap", "handoff-failure", "stale-assumption",
                                 "duplicate-work", "financial-exposure", "opportunity", "precedent"})


if __name__ == "__main__":
    unittest.main()
