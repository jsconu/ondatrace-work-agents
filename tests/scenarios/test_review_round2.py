"""Regression tests for the second code review (detectors, organization, workspace, PR #1).

Each test reproduces a case a reviewer found by hand.
"""

import json
import unittest

from core.detect import detect
from core.entity_resolution import similarity
from core.organization import Organization
from core.views import build_view
from core.workspace import MemoryPersonal, MemoryTeam, Workspace

from .org import REGISTRY, model, profile, rec, store

MODEL = model([{"id": "secret", "members": ["eng-1"]}, {"id": "hr", "members": ["sponsor-1"]}])


def findings(s, name):
    return sorted((r for r in s.values() if r.get("data", {}).get("pattern") == name), key=lambda r: r["id"])


def work(id, owner, summary=None, status="in_sprint", audience="launch-org", **data):
    fields = {k: data.pop(k) for k in ("depends_on", "supports", "updated_day") if k in data}
    return rec(id, "work_item", owner, summary or id, status=status, audience=audience, data=data, **fields)


def rel(frm, type_, to, **kw):
    return {"from": frm, "type": type_, "to": to, "audience": "all", "verified": True, **kw}


class PrivateRecordsNeverShapeFindings(unittest.TestCase):
    def test_a_link_through_a_private_record_produces_no_shared_finding(self):
        extra = [rec("commitment-x", "commitment", "account-owner-2", "Promise X", basis="promise", due_day=30,
                     depends_on=["work-private"]),
                 work("work-private", "eng-1", audience="secret", depends_on=["work-pub"]),
                 work("work-pub", "prod-2", "Public widget", status="cancelled")]
        s, _ = detect(store(extra=extra), 10, MODEL)
        shared = [f for f in findings(s, "scope-discrepancy") if f["audience"] == "launch-org"]
        self.assertEqual(shared, [])

    def test_a_private_record_does_not_narrow_a_finding_others_already_see(self):
        pair = [work("w-a", "prod-1", resource="analyst-1", start_day=10, end_day=20, allocation=60),
                work("w-b", "prod-2", resource="analyst-1", start_day=10, end_day=20, allocation=60)]
        s, _ = detect(store(extra=pair), 10, MODEL)
        before = findings(s, "resource-contention")[0]
        s["w-c"] = work("w-c", "eng-1", audience="secret", resource="analyst-1", start_day=10, end_day=20, allocation=10)
        s, alerts = detect(s, 11, MODEL)
        after = s[before["id"]]
        self.assertEqual(after["audience"], "launch-org")
        self.assertEqual(after["summary"], before["summary"])
        self.assertEqual(alerts, [], "nothing visible changed, so nobody is alerted")

    def test_the_sweep_never_touches_records_it_did_not_write(self):
        undecorated = lambda ctx: []
        fake = rec("duplicate-work-x", "risk", "eng-1", "Imported text claiming to be a finding",
                   data={"pattern": "duplicate-work"})
        s, _ = detect(store(extra=[fake]), 10, MODEL, detectors=[undecorated])
        self.assertEqual(s["conflict-commitment-a"]["status"], "open")
        self.assertEqual(s["duplicate-work-x"]["status"], "active")
        s, _ = detect(s, 11, MODEL)
        self.assertEqual(s["duplicate-work-x"]["status"], "active", "no derived_by marker, so not ours to resolve")


class OrganizationRules(unittest.TestCase):
    def test_an_unverified_reporting_line_grants_no_approval(self):
        o = Organization([rel("account-owner-2", "reports_to", "outsider-1", verified=False)], MODEL)
        self.assertEqual(o.approvers("commitment-a", store(), 10, exposure=5), [])

    def test_a_hidden_relationship_does_not_decide_who_is_told(self):
        o = Organization([rel("prod-2", "contributes_to", "objective-portal", audience="hr")], MODEL)
        _, alerts = detect(store(), 10, MODEL, org=o)
        self.assertNotIn("prod-2", [a["to"] for a in alerts if a["record"] == "conflict-commitment-a"])

    def test_departed_managers_are_skipped_up_the_line(self):
        o = Organization([rel("eng-1", "reports_to", "lead-1"), rel("lead-1", "reports_to", "sponsor-1")], MODEL,
                         people_status={"eng-1": "left", "lead-1": "left"})
        _, alerts = detect(store(), 10, MODEL, org=o)
        roles = {a["to"]: a["role"] for a in alerts if a["record"] == "conflict-commitment-a"}
        self.assertEqual(roles.get("sponsor-1"), "act")
        self.assertNotIn("lead-1", roles)

    def test_escalation_uses_the_findings_total_not_one_input(self):
        second = rec("c2", "commitment", "account-owner-3", "Second", basis="promise", due_day=14,
                     depends_on=["work-portal"], data={"value": 300})
        s = store(extra=[second])
        s["commitment-a"]["data"] = {"value": 300}
        o = Organization([rel("sponsor-1", "approves", "objective-portal", limit=10**6)], MODEL, escalation_threshold=500)
        s["c2"]["supports"] = ["objective-portal"]
        out, alerts = detect(s, 10, MODEL, org=o)
        roles = {a["to"]: a["role"] for a in alerts if a["record"] == "financial-exposure-work-portal"}
        self.assertEqual(out["financial-exposure-work-portal"]["data"]["total_value"], 600)
        self.assertEqual(roles.get("sponsor-1"), "act")

    def test_alerts_carry_the_capacity_the_person_holds(self):
        o = Organization([rel("prod-1", "contributes_to", "objective-portal", capacity="product manager")], MODEL)
        _, alerts = detect(store(), 10, MODEL, org=o)
        alert = next(a for a in alerts if a["record"] == "conflict-commitment-a" and a["to"] == "prod-1")
        self.assertEqual(alert["capacity"], "product manager")

    def test_ownership_gap_names_what_happened_and_always_routes(self):
        o = Organization([rel("prod-1", "contributes_to", "objective-portal")], MODEL, people_status={"eng-1": "moved_teams"})
        s, alerts = detect(store(), 10, MODEL, org=o)
        gap = s["ownership-gap-work-portal"]
        self.assertIn("status changed (moved teams)", gap["summary"])
        self.assertIn("prod-1", [a["to"] for a in alerts if a["record"] == gap["id"]])

    def test_only_a_true_opt_in_sends_an_upstream_notice(self):
        s = store(extra=[work("w-up", "eng-2", audience="all", data_sprint=None, sprint_end_day=30)])
        s["commitment-a"].update(depends_on=["w-up"], audience="personal:account-owner-2",
                                 data={"share_with_upstream": "no"})
        out, _ = detect(s, 10, MODEL)
        self.assertFalse([r for r in out if r.startswith("notice-")])


class Detectors(unittest.TestCase):
    def test_contention_counts_only_work_active_at_the_same_time(self):
        s, _ = detect(store(extra=[
            work("a", "eng-1", resource="r", start_day=1, end_day=10, allocation=60),
            work("b", "eng-2", resource="r", start_day=9, end_day=20, allocation=30),
            work("c", "prod-2", resource="r", start_day=19, end_day=30, allocation=60)]), 10, MODEL)
        self.assertEqual(findings(s, "resource-contention"), [])

    def test_precedent_compares_what_conflicts_are_about(self):
        other = rec("commitment-z", "commitment", "account-owner-3", "Warehouse scanners for customer Z",
                    basis="promise", status="fulfilled", due_day=30)
        old = rec("conflict-z", "conflict", "account-owner-3", "Commitment due day 30 may not hold. Its dependency "
                  "sits in a sprint ending day 40 with no confirmed date", basis="inference", status="resolved",
                  about=["commitment-z"], data={"question": "?"})
        s, _ = detect(store(extra=[other, old]), 10, MODEL)
        self.assertEqual(findings(s, "precedent"), [])

    def test_name_matching_keeps_distinct_ideas_apart(self):
        self.assertEqual(similarity("Dashboard", "Report")[0], 0.0)
        self.assertLess(similarity("Go live party", "Payroll implementation")[0], 0.5)
        s, _ = detect(store(extra=[work("w-1", "eng-1", "Update dashboard"), work("w-2", "eng-2", "Update report")]), 10, MODEL)
        self.assertEqual(findings(s, "duplicate-work"), [])

    def test_replaced_decisions_drop_out_and_three_way_splits_are_one_finding(self):
        d = lambda i, v, **kw: rec(i, "decision", "sponsor-1", i, basis="decision", status="approved",
                                   data={"sets": {"scope:sso": v}, **kw})
        s, _ = detect(store(extra=[d("d-old", "excluded"), d("d-new", "included", replaces=["d-old"])]), 10, MODEL)
        self.assertEqual(findings(s, "decision-contradiction"), [])
        s, _ = detect(store(extra=[d("d-1", "a"), d("d-2", "b"), d("d-3", "c")]), 10, MODEL)
        [f] = findings(s, "decision-contradiction")
        self.assertEqual(sorted(f["data"]["values"]), ["d-1", "d-2", "d-3"])

    def test_retired_objectives_are_found_at_any_depth(self):
        extra = [rec("initiative-p", "initiative", "prod-2", "Payroll v2", supports=["objective-payroll"])]
        records = store(extra=extra)
        records["objective-payroll"]["status"] = "retired"
        records["work-payroll"]["supports"] = ["initiative-p"]
        s, _ = detect(records, 10, MODEL)
        self.assertIn("strategic-misalignment-work-payroll", s)


class ViewsAndWorkspace(unittest.TestCase):
    def test_owned_work_is_listed_even_outside_the_modules_scope(self):
        extra = [rec("metric-mine", "metric", "prod-2", "Payroll cost", status="red", supports=["objective-payroll"]),
                 rec("decision-mine", "decision", "prod-2", "Payroll vendor", basis="decision", status="approved",
                     supports=["objective-payroll"])]
        s, _ = detect(store(extra=extra), 10, MODEL)
        p = profile("prod-2", ("own_business_outcomes", ["objective-portal"]), ("coordinate_teams", ["objective-portal"]))
        view = build_view("prod-2", p, s, MODEL, REGISTRY)
        items = {m["type"]: [i["record"] for i in m["items"]] for m in view["modules"]}
        self.assertIn("metric-mine", items["kpi_exceptions"])
        self.assertIn("decision-mine", items["decision_log"])

    def test_the_workspace_uses_the_teams_organization_and_suggests_duplicates(self):
        org_doc = {"relationships": [rel("proj-1", "approves", "objective-launch", limit=10**6, audience="launch")],
                   "escalation_threshold": 1000}
        team = MemoryTeam("launch", ["proj-1", "eng-1"], publisher="proj-1", organization=org_doc)
        prof = lambda who, sig: {"id": "p", "identity": who, "title": who, "confirmed": True,
                                 "responsibilities": [{"id": "r", "summary": sig, "signal": sig, "source": "stated"}],
                                 "sharing": {"private_topics": []}, "layout": {"mode": "full"}}
        eng = Workspace(MemoryPersonal(prof("eng-1", "build_in_iterations")), [team], REGISTRY)
        proj = Workspace(MemoryPersonal(prof("proj-1", "coordinate_teams")), [team], REGISTRY)
        eng.add([{"id": "w", "kind": "work_item", "summary": "Payroll export service", "data": {"sprint_end_date": "2027-03-01"}}], "2027-01-10")
        handle, _ = eng.share("w", team, "Payroll export service", ["sprint_end_date"])
        proj.approve(team, handle)
        proj.add([{"id": "deal", "kind": "commitment", "basis": "promise", "status": "active", "summary": "Deal",
                   "due_date": "2027-02-01", "depends_on": ["eng-1-w"], "supports": ["objective-launch"],
                   "data": {"value": 5000}},
                  {"id": "mine", "kind": "work_item", "summary": "Export service for payroll"}], "2027-01-10")
        self.assertIsNotNone(proj.organization(proj.model()))
        text, _, _ = proj.refresh("2027-01-10", lambda v, t: json.dumps(v))
        self.assertIn("may be the same thing", text)


if __name__ == "__main__":
    unittest.main()


class Leftovers(unittest.TestCase):
    def test_follow_ups_use_dates_when_the_decision_has_one(self):
        decision = rec("decision-d", "decision", "sponsor-1", "Approved", basis="decision",
                       status="awaiting_customer_confirmation", depends_on=["commitment-a"],
                       data={"approved_option": "pilot", "approved_date": "2027-01-31"})
        out, _ = detect(store(extra=[decision]), 10, MODEL)
        followup = out["followup-decision-d-commitment-a"]
        self.assertEqual(followup["due_date"], "2027-02-01")
        self.assertNotIn("due_day", followup)

    def test_every_derived_record_is_marked(self):
        s, _ = detect(store(extra=[work("w-1", "eng-1", "Expense report export"),
                                   work("w-2", "eng-2", "Export of expense reports")]), 10, MODEL)
        self.assertEqual(s["conflict-commitment-a"]["data"]["derived_by"], "detect")
        self.assertEqual(s["duplicate-work-w-1-w-2"]["data"]["derived_by"], "detectors")
        self.assertNotIn("derived_by", s["commitment-a"].get("data", {}))

    def test_every_section_has_one_definition(self):
        """A section needs its block in core.sections and its words in the registry, and must show something."""
        from core.sections import SECTIONS, Section
        self.assertEqual(set(SECTIONS), set(REGISTRY["modules"]))
        for name, section in SECTIONS.items():
            with self.subTest(section=name):
                self.assertTrue(type(section).flags is not Section.flags or type(section).lists is not Section.lists)
                self.assertTrue(REGISTRY["modules"][name]["label"] and REGISTRY["modules"][name]["when_empty"])
