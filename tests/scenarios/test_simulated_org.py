"""A simulated organization of about 40 people across four initiatives.

One infrastructure delay should travel from engineering through features,
implementations and customer promises to sales deals, reach the right people
with the right role, and leave unrelated initiatives alone. Privacy and
responsibility rules are checked for every person and every derived record.
"""

import json
import time
import unittest
from pathlib import Path

from core.access import build_model, can_read, visible_records
from core.detect import detect
from core.organization import Organization
from core.views import build_view

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = json.loads((ROOT / "modules" / "registry.json").read_text())
INITIATIVES = ["portal", "payroll", "billing", "mobile"]


def build_org():
    people, rels, records, profiles = [], [], [], {}

    def person(pid, role, manager=None):
        people.append({"id": pid, "display_name": pid, "role": role, "demo_viewer": False})
        if manager:
            rels.append({"from": pid, "type": "reports_to", "to": manager, "audience": "all-staff", "verified": True})

    def record(rid, kind, owner, audience, summary=None, status="active", **fields):
        records.append({"id": rid, "version": 1, "kind": kind, "summary": summary or rid, "basis": fields.pop("basis", "observed"),
                        "owner": owner, "audience": audience, "status": status, **fields})

    def prof(pid, *resps):
        profiles[pid] = {"id": f"p-{pid}", "identity": pid, "title": pid, "confirmed": True,
                         "responsibilities": [{"id": f"r{i}", "summary": s, "signal": s, "source": "stated", "scope": list(scope)}
                                              for i, (s, scope) in enumerate(resps)],
                         "sharing": {"private_topics": []}, "layout": {"mode": "full"}}

    person("ceo", "chief executive")
    person("vp-product", "vp of product", "ceo")
    person("vp-eng", "vp of engineering", "ceo")
    person("vp-cs", "vp of customer success", "ceo")
    person("platform-lead", "platform engineering lead", "vp-eng")
    person("platform-eng", "platform engineer", "platform-lead")
    person("finance-1", "finance analyst", "ceo")
    person("ops-1", "operations coordinator", "ceo")
    groups = {"all-staff": None, "platform": ["platform-lead", "platform-eng", "vp-eng"]}
    prof("platform-eng", ("build_in_iterations", []))
    prof("ceo", ("own_business_outcomes", ["objective-growth"]))
    prof("finance-1", ("run_operations", []))

    record("objective-growth", "objective", "ceo", "all-staff", "Grow recurring revenue", basis="decision")
    record("infra-auth", "work_item", "platform-eng", "all-staff", "Identity service upgrade", status="in_sprint",
           data={"sprint_end_day": 18})
    rels.append({"from": "vp-eng", "type": "approves", "to": "objective-growth", "audience": "all-staff",
                 "verified": True, "limit": 2000000, "capacity": "engineering approver"})

    for n, name in enumerate(INITIATIVES):
        g = f"team-{name}"
        pm, lead, proj = f"{name}-pm", f"{name}-lead", f"{name}-proj"
        engs = [f"{name}-eng-{i}" for i in (1, 2)]
        consultant, csm, ae = f"{name}-consultant", f"{name}-csm", f"{name}-ae"
        person(pm, "product manager", "vp-product"); person(lead, "engineering lead", "vp-eng")
        for e in engs:
            person(e, "software engineer", lead)
        person(proj, "project manager", "vp-product"); person(consultant, "implementation consultant", proj)
        person(csm, "customer success manager", "vp-cs"); person(ae, "account executive", "vp-cs")
        groups[g] = [pm, lead, *engs, proj, consultant, csm, ae, "vp-product", "vp-eng", "vp-cs", "ceo"]

        objective, feature, impl = f"objective-{name}", f"feature-{name}", f"impl-{name}"
        record(objective, "objective", "vp-product", g, f"Launch {name}", basis="decision", supports=["objective-growth"])
        # Only the portal feature needs the identity service.
        record(feature, "work_item", engs[0], g, f"{name.title()} core feature", status="in_sprint",
               supports=[objective], depends_on=["infra-auth"] if name == "portal" else [],
               data={"sprint_end_day": 12 + n})
        record(impl, "work_item", consultant, g, f"{name.title()} customer rollout", status="planned",
               depends_on=[feature], data={"sprint_end_day": 14 + n})
        # The portal's customer team agreed to let upstream owners know when they're blocking it.
        record(f"promise-{name}", "commitment", csm, g, f"{name.title()} live for the customer by day 20",
               basis="promise", due_day=20, depends_on=[impl], supports=[objective],
               data={"value": 400000, "share_with_upstream": name == "portal"})
        record(f"deal-{name}", "commitment", ae, g, f"{name.title()} expansion deal closes day 22",
               basis="promise", due_day=22, depends_on=[f"promise-{name}"], supports=[objective], data={"value": 900000})
        record(f"metric-{name}", "metric", proj, g, f"{name.title()} plan: green", status="green", supports=[objective])
        record(f"note-{name}", "note", engs[1], f"personal:{engs[1]}", f"Private: worried about {name} estimates",
               basis="inference", status="draft")

        for who, signal in ((pm, "own_customer_problems"), (proj, "coordinate_teams"), (csm, "own_business_outcomes"),
                            (ae, "own_business_outcomes")):
            prof(who, (signal, [objective]))
            rels.append({"from": who, "type": "contributes_to", "to": objective, "audience": g, "verified": True,
                         "capacity": signal})
        for e in engs + [consultant, lead]:
            prof(e, ("build_in_iterations", []))

    groups["all-staff"] = [p["id"] for p in people]
    model = build_model({"identities": people, "groups": [{"id": g, "members": m} for g, m in groups.items()]})
    org = Organization(rels, model, escalation_threshold=500000)
    return model, org, {r["id"]: r for r in records}, profiles


MODEL, ORG, STORE, PROFILES = build_org()


def delayed(day=30):
    """The platform engineer's identity service slips to day 30."""
    store = json.loads(json.dumps(STORE))
    store["infra-auth"]["data"]["sprint_end_day"] = day
    return store


class Scale(unittest.TestCase):
    def test_the_organization_is_about_forty_people(self):
        self.assertGreaterEqual(len(MODEL["identities"]), 40)

    def test_calm_week_has_no_conflicts(self):
        out, alerts = detect(json.loads(json.dumps(STORE)), 10, MODEL, org=ORG)
        self.assertEqual([r["id"] for r in out.values() if r["kind"] == "conflict"], [])

    def test_detection_and_every_hub_run_quickly(self):
        start = time.perf_counter()
        out, _ = detect(delayed(), 10, MODEL, org=ORG)
        for pid, profile in PROFILES.items():
            build_view(pid, profile, out, MODEL, REGISTRY)
        self.assertLess(time.perf_counter() - start, 1.0)


class Propagation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out, cls.alerts = detect(delayed(), 10, MODEL, org=ORG)

    def roles(self, record):
        return {a["to"]: a["role"] for a in self.alerts if a["record"] == record}

    def test_the_delay_travels_from_engineering_to_the_sales_deal(self):
        self.assertEqual(self.out["conflict-promise-portal"]["data"]["blocking"], ["infra-auth"])
        self.assertEqual(self.out["conflict-deal-portal"]["data"]["blocking"], ["infra-auth"])

    def test_unrelated_initiatives_are_untouched(self):
        for name in INITIATIVES[1:]:
            self.assertNotIn(f"conflict-promise-{name}", self.out)
            self.assertNotIn(f"conflict-deal-{name}", self.out)

    def test_the_people_who_must_act_are_told_to_act(self):
        self.assertEqual(self.roles("conflict-promise-portal")["portal-csm"], "act")
        self.assertEqual(self.roles("conflict-deal-portal")["portal-ae"], "act")

    def test_a_blocker_outside_the_team_gets_a_minimal_notice_only_when_the_owner_opted_in(self):
        self.assertEqual(self.out["conflict-promise-portal"]["data"]["unreachable_blockers"], ["platform-eng"])
        notice = self.out["notice-promise-portal-infra-auth"]
        self.assertEqual(notice["audience"], "personal:platform-eng")
        self.assertEqual(notice["about"], ["infra-auth"])
        self.assertEqual(self.roles(notice["id"]), {"platform-eng": "act"})
        self.assertNotIn("notice-deal-portal-infra-auth", self.out, "the deal's owner didn't opt in")
        self.assertNotIn("900", json.dumps(notice), "no deal value travels")

    def test_the_notice_resolves_when_the_work_is_back_on_time(self):
        fixed = json.loads(json.dumps(self.out))
        fixed["infra-auth"] = dict(fixed["infra-auth"], data={"sprint_end_day": 10}, version=fixed["infra-auth"]["version"] + 1)
        out, _ = detect(fixed, 12, MODEL, org=ORG)
        self.assertEqual(out["notice-promise-portal-infra-auth"]["status"], "resolved")

    def test_contributors_are_informed_and_high_value_goes_to_the_approver(self):
        deal = self.roles("conflict-deal-portal")
        self.assertEqual(deal["portal-pm"], "inform")
        self.assertEqual(deal["vp-eng"], "act", "a 900,000 deal is above the escalation threshold")
        self.assertNotIn("vp-eng", self.roles("conflict-promise-portal"), "a 400,000 promise is below it")

    def test_owners_in_the_middle_of_the_chain_are_informed(self):
        promise = self.roles("conflict-promise-portal")
        self.assertEqual(promise["portal-eng-1"], "inform", "owns the feature in between")
        self.assertEqual(promise["portal-consultant"], "inform", "owns the rollout in between")

    def test_someone_who_should_act_but_cannot_read_a_finding_is_named_on_it(self):
        exposure = self.out["financial-exposure-infra-auth"]
        self.assertEqual(exposure["data"]["unreachable"], ["platform-eng"])

    def test_financial_exposure_adds_up_what_one_delay_threatens(self):
        exposure = self.out["financial-exposure-infra-auth"]
        self.assertEqual(exposure["data"]["total_value"], 1300000)

    def test_rerunning_at_scale_alerts_nobody(self):
        _, again = detect(json.loads(json.dumps(self.out)), 11, MODEL, org=ORG)
        self.assertEqual(again, [])


class PrivacyAndResponsibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out, cls.alerts = detect(delayed(), 10, MODEL, org=ORG)
        cls.views = {pid: build_view(pid, p, cls.out, MODEL, REGISTRY) for pid, p in PROFILES.items()}

    def test_every_alert_goes_to_someone_who_can_read_it(self):
        for alert in self.alerts:
            self.assertTrue(can_read(alert["to"], self.out[alert["record"]], MODEL), alert)

    def test_every_derived_record_is_readable_by_its_whole_audience_down_to_its_inputs(self):
        members = lambda aud: MODEL["groups"].get(aud) or {aud.split(":", 1)[1]}
        for record in self.out.values():
            if record["kind"] not in ("conflict", "risk", "observation", "followup"):
                continue
            for ref in record.get("about", []) + record.get("data", {}).get("blocking", []):
                for who in members(record["audience"]):
                    self.assertTrue(can_read(who, self.out[ref], MODEL), f"{who} reads {record['id']} but not {ref}")

    def test_hubs_only_ever_contain_records_their_owner_can_read(self):
        for pid, view in self.views.items():
            readable = {r["id"] for r in visible_records(pid, self.out, MODEL)}
            self.assertLessEqual(set(view["records"]), readable, pid)

    def test_private_notes_appear_in_no_one_elses_hub(self):
        for pid, view in self.views.items():
            for name in INITIATIVES:
                if pid != f"{name}-eng-2":
                    self.assertNotIn(f"note-{name}", json.dumps(view), pid)

    def test_only_the_affected_initiative_gets_flags(self):
        for name in INITIATIVES[1:]:
            for role in ("pm", "proj", "csm", "ae"):
                flagged = [h["record"] for h in self.views[f"{name}-{role}"]["highlights"]]
                self.assertFalse([r for r in flagged if "portal" in r or r == "infra-auth"], f"{name}-{role}: {flagged}")

    def test_the_portal_project_manager_sees_a_green_plan_with_conflicting_evidence(self):
        flagged = [h["record"] for h in self.views["portal-proj"]["highlights"]]
        self.assertIn("metric-portal", flagged)
        self.assertEqual(self.views["portal-proj"]["action"]["id"], "verify_forecast_find_owner_draft_decision_request")

    def test_the_platform_engineer_sees_their_late_work_first(self):
        self.assertEqual(self.views["platform-eng"]["action"]["id"], "confirm_earliest_feasible_date_or_request_help")

    def test_finance_sees_nothing_from_the_initiatives(self):
        view = self.views["finance-1"]
        self.assertEqual(view["highlights"], [])
        self.assertFalse([r for r in view["records"] if r.startswith(("promise-", "deal-", "conflict-"))])


if __name__ == "__main__":
    unittest.main()
