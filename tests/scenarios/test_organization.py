"""People, capacities, approval rights and routing."""

import unittest

from core.detect import detect
from core.organization import Organization, OrganizationError

from .org import model, store

MODEL = model()


def rel(frm, type_, to, **kw):
    base = {"from": frm, "type": type_, "to": to, "source": "test", "confidence": "high",
            "audience": "all", "since": 0, "until": None, "verified": True}
    base.update(kw)
    return base


BASE = [
    rel("eng-1", "reports_to", "lead-1"), rel("eng-2", "reports_to", "lead-1"),
    rel("lead-1", "reports_to", "sponsor-1"), rel("account-owner-2", "reports_to", "proj-1"),
    rel("prod-1", "contributes_to", "objective-portal", capacity="product manager"),
    rel("proj-1", "contributes_to", "objective-portal", capacity="project manager"),
    rel("proj-1", "contributes_to", "objective-payroll", capacity="program manager"),
    rel("sponsor-1", "approves", "objective-portal", capacity="executive sponsor", limit=500000),
]


def org(extra=(), drop_types=(), **kw):
    links = [r for r in BASE if r["type"] not in drop_types] + list(extra)
    return Organization(links, MODEL, **kw)


def valued(value):
    s = store()
    s["commitment-a"]["data"] = {"value": value}
    return s


def roles(alerts, record="conflict-commitment-a"):
    return {a["to"]: a["role"] for a in alerts if a["record"] == record}


class Capacities(unittest.TestCase):
    def test_one_person_holds_several_capacities_on_different_initiatives(self):
        self.assertEqual(org().capacities("proj-1", 10), [
            ("program manager", "objective-payroll", "contributes_to"),
            ("project manager", "objective-portal", "contributes_to"),
        ])

    def test_relationships_the_viewer_cannot_see_do_not_exist_for_them(self):
        hidden = rel("prod-2", "contributes_to", "objective-portal", capacity="advisor", audience="personal:prod-2")
        o = org([hidden])
        self.assertEqual(o.capacities("prod-2", 10, viewer="prod-1"), [])
        self.assertEqual(len(o.capacities("prod-2", 10, viewer="prod-2")), 1)

    def test_expired_relationships_are_ignored(self):
        o = org([rel("eng-2", "contributes_to", "objective-portal", until=5)])
        self.assertNotIn("eng-2", o.contributors("objective-portal", store(), 10))

    def test_bad_relationships_are_refused(self):
        with self.assertRaises(OrganizationError):
            org([rel("ghost", "reports_to", "lead-1")])
        with self.assertRaises(OrganizationError):
            org([rel("eng-1", "likes", "lead-1")])


class Routing(unittest.TestCase):
    def test_contributors_to_the_objective_are_informed(self):
        _, alerts = detect(store(), 10, MODEL, org=org())
        r = roles(alerts)
        self.assertEqual(r["prod-1"], "inform")
        self.assertEqual(r["proj-1"], "inform")
        self.assertEqual(r["eng-1"], "act")

    def test_high_exposure_asks_the_approver_to_act(self):
        _, alerts = detect(valued(250000), 10, MODEL, org=org(escalation_threshold=100000))
        self.assertEqual(roles(alerts).get("sponsor-1"), "act")

    def test_low_exposure_does_not_escalate(self):
        _, alerts = detect(valued(50000), 10, MODEL, org=org(escalation_threshold=100000))
        self.assertNotIn("sponsor-1", roles(alerts))

    def test_exposure_above_the_approval_limit_goes_up_the_reporting_line(self):
        _, alerts = detect(valued(900000), 10, MODEL, org=org(escalation_threshold=100000))
        r = roles(alerts)
        self.assertNotIn("sponsor-1", r)
        self.assertEqual(r["proj-1"], "act", "the commitment owner's manager")

    def test_unverified_approval_rights_grant_nothing(self):
        unverified = rel("prod-2", "approves", "objective-portal", limit=10**9, verified=False)
        _, alerts = detect(valued(250000), 10, MODEL, org=org([unverified], escalation_threshold=100000))
        self.assertNotEqual(roles(alerts).get("prod-2"), "act")

    def test_delegated_approval_goes_to_the_delegate(self):
        delegation = rel("sponsor-1", "delegates_to", "lead-1")
        _, alerts = detect(valued(250000), 10, MODEL, org=org([delegation], escalation_threshold=100000))
        r = roles(alerts)
        self.assertEqual(r["lead-1"], "act")
        self.assertNotEqual(r.get("sponsor-1"), "act")

    def test_work_owned_by_someone_who_left_goes_to_their_manager(self):
        _, alerts = detect(store(), 10, MODEL, org=org(people_status={"eng-1": "left"}))
        r = roles(alerts)
        self.assertNotIn("eng-1", r)
        self.assertEqual(r["lead-1"], "act")

    def test_routing_never_reaches_someone_who_cannot_read_the_record(self):
        outsider = rel("outsider-1", "contributes_to", "objective-portal")
        _, alerts = detect(store(), 10, MODEL, org=org([outsider]))
        self.assertNotIn("outsider-1", roles(alerts))


if __name__ == "__main__":
    unittest.main()
