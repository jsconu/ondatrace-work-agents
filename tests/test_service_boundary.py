"""Issue 08: test the service boundary before expansion.

Acceptance: revoked, unrelated, cross-tenant and operator accounts obtain no
restricted content, including via counts, caches or search.
"""

import copy
import json
import unittest
from pathlib import Path

from core.replay import replay
from core.access import build_model
from core.contracts import ContractError
from core.service import AuthError, NotFound, Service

ROOT = Path(__file__).resolve().parent.parent
ACME = ROOT / "examples" / "acme"
REGISTRY = json.loads((ROOT / "modules" / "registry.json").read_text())
IDENTITIES = json.loads((ACME / "identities.json").read_text())
BASELINE = json.loads((ACME / "records.json").read_text())["records"]
EVENTS = json.loads((ACME / "events.json").read_text())["events"]
OPENING = list(replay(BASELINE, EVENTS, build_model(IDENTITIES), "ev-1-replay")[0].values())
PROFILES = {
    i: json.loads((ROOT / "profiles" / f"{n}.json").read_text())
    for i, n in {"eng-1": "acme-engineer", "proj-1": "acme-project-manager",
                 "sponsor-1": "acme-sponsor", "outsider-1": "acme-finance-analyst"}.items()
}
SECRET_TERMS = ["acme", "plat-412", "sso", "single sign-on", "contractor", "day 14"]


def second_tenant_records():
    """Same ids and people, different content, so a cross-tenant leak is visible."""
    records = copy.deepcopy(OPENING)
    for n, record in enumerate(records):
        record["summary"] = f"Tenant B: unrelated record {n}"
        record.pop("data", None)
        record.pop("due_day", None)
    return records


def leaks(payload) -> list:
    text = json.dumps(payload).lower()
    return [term for term in SECRET_TERMS if term in text]


class Base(unittest.TestCase):
    def setUp(self):
        self.svc = Service(REGISTRY)
        self.svc.add_tenant("tenant-a", IDENTITIES, OPENING)
        self.svc.add_tenant("tenant-b", IDENTITIES, second_tenant_records())

    def probe_everything(self, token, record_ids=("commitment-17", "note-eng-1", "conflict-commitment-17")):
        """Every read path a session has. Returns whatever came back."""
        out = {"list": self.svc.list(token), "counts": self.svc.counts(token), "alerts": self.svc.alerts(token),
               "search": [self.svc.search(token, term) for term in SECRET_TERMS]}
        out["reads"] = {}
        for rid in record_ids:
            try:
                out["reads"][rid] = self.svc.read(token, rid)
            except NotFound as error:
                out["reads"][rid] = str(error)
        return out


class Unrelated(Base):
    def test_unrelated_account_gets_nothing_by_any_path(self):
        token = self.svc.login("tenant-a", "outsider-1")
        got = self.probe_everything(token)
        self.assertEqual(got["list"], [])
        self.assertEqual(got["counts"], {"records": 0, "conflicts": 0, "decisions": 0})
        self.assertEqual(got["alerts"], [])
        self.assertTrue(all(hits == [] for hits in got["search"]))
        self.assertEqual(leaks(got), [])

    def test_forbidden_and_missing_look_the_same(self):
        token = self.svc.login("tenant-a", "outsider-1")
        with self.assertRaises(NotFound) as forbidden:
            self.svc.read(token, "commitment-17")
        with self.assertRaises(NotFound) as missing:
            self.svc.read(token, "no-such-record")
        self.assertEqual(str(forbidden.exception), str(missing.exception))

    def test_unrelated_view_is_empty(self):
        token = self.svc.login("tenant-a", "outsider-1")
        view = self.svc.view(token, PROFILES["outsider-1"])
        self.assertEqual(view["records_visible"], 0)
        self.assertEqual(leaks(view), [])

    def test_private_note_is_invisible_to_the_sponsor(self):
        token = self.svc.login("tenant-a", "sponsor-1")
        with self.assertRaises(NotFound):
            self.svc.read(token, "note-eng-1")
        self.assertEqual(self.svc.search(token, "contractor"), [])


class Revoked(Base):
    def test_revoked_session_stops_working_at_once(self):
        token = self.svc.login("tenant-a", "eng-1")
        self.assertIn("commitment-17", self.svc.list(token))
        self.svc.revoke("tenant-a", "eng-1")
        for call in (lambda: self.svc.list(token), lambda: self.svc.counts(token),
                     lambda: self.svc.search(token, "SSO"), lambda: self.svc.read(token, "commitment-17"),
                     lambda: self.svc.alerts(token), lambda: self.svc.view(token, PROFILES["eng-1"])):
            with self.assertRaises(AuthError):
                call()

    def test_revoked_person_cannot_sign_in_again(self):
        self.svc.revoke("tenant-a", "eng-1")
        with self.assertRaises(AuthError):
            self.svc.login("tenant-a", "eng-1")

    def test_cached_view_is_not_served_after_a_group_change(self):
        token = self.svc.login("tenant-a", "proj-1")
        before = self.svc.view(token, PROFILES["proj-1"])
        self.assertGreater(before["records_visible"], 0)
        self.svc.remove_from_group("tenant-a", "proj-1", "portal-launch-group")
        after = self.svc.view(token, PROFILES["proj-1"])
        self.assertEqual(after["records_visible"], 0)
        self.assertEqual(self.svc.counts(token)["records"], 0)
        self.assertEqual(self.svc.search(token, "PLAT-412"), [])

    def test_queued_alerts_are_not_delivered_after_access_is_lost(self):
        token = self.svc.login("tenant-a", "eng-1")
        forecast = copy.deepcopy(next(r for r in OPENING if r["id"] == "forecast-412"))
        forecast.update(version=2, status="confirmed", updated_day=10,
                        data={"sprint_end_day": 22, "confirmed_day": 10, "full_delivery_day": 18})
        self.svc.write(token, forecast, 1)
        owner = self.svc.login("tenant-a", "account-owner-2")
        self.assertTrue(self.svc.alerts(owner), "the conflict update was announced")
        self.svc.remove_from_group("tenant-a", "account-owner-2", "portal-launch-group")
        self.assertEqual(self.svc.alerts(owner), [])


class CrossTenant(Base):
    def test_same_id_gives_each_tenant_only_its_own_content(self):
        a = self.svc.login("tenant-a", "proj-1")
        b = self.svc.login("tenant-b", "proj-1")
        self.assertIn("SSO", self.svc.read(a, "commitment-17")["summary"])
        b_record = self.svc.read(b, "commitment-17")
        self.assertTrue(b_record["summary"].startswith("Tenant B:"))
        self.assertEqual(leaks(b_record), [])

    def test_search_counts_and_views_never_cross_tenants(self):
        b = self.svc.login("tenant-b", "proj-1")
        self.assertEqual(self.svc.search(b, "PLAT-412"), [])
        self.assertEqual(self.svc.search(b, "Acme"), [])
        self.assertEqual(leaks(self.svc.view(b, PROFILES["proj-1"])), [])

    def test_a_tenant_a_write_changes_nothing_in_tenant_b(self):
        a = self.svc.login("tenant-a", "eng-1")
        b = self.svc.login("tenant-b", "eng-1")
        before = self.svc.read(b, "work-412")
        work = self.svc.read(a, "work-412")
        work.update(version=work["version"] + 1, status="done")
        self.svc.write(a, work, work["version"] - 1)
        self.assertEqual(self.svc.read(b, "work-412"), before)

    def test_unknown_tenant_cannot_sign_in(self):
        with self.assertRaises(AuthError):
            self.svc.login("tenant-c", "proj-1")


class Operator(Base):
    def setUp(self):
        super().setUp()
        self.op = self.svc.operator_login()
        user = self.svc.login("tenant-a", "proj-1")
        self.svc.list(user)
        self.svc.search(user, "SSO")

    def test_operator_cannot_use_any_content_path(self):
        for call in (lambda: self.svc.list(self.op), lambda: self.svc.counts(self.op),
                     lambda: self.svc.search(self.op, "SSO"), lambda: self.svc.read(self.op, "commitment-17"),
                     lambda: self.svc.view(self.op, PROFILES["proj-1"]), lambda: self.svc.alerts(self.op)):
            with self.assertRaises(AuthError):
                call()

    def test_operator_metrics_are_content_free(self):
        metrics = self.svc.metrics(self.op)
        self.assertEqual(set(metrics), {"requests", "denied", "writes", "write_conflicts"})
        self.assertTrue(all(isinstance(v, int) for v in metrics.values()))
        audit = self.svc.audit_summary(self.op)
        self.assertEqual(set(audit), {"allowed", "denied"})
        text = json.dumps([metrics, audit]).lower()
        for term in SECRET_TERMS + ["tenant-a", "proj-1", "commitment"]:
            self.assertNotIn(term, text)

    def test_users_cannot_read_operator_metrics(self):
        user = self.svc.login("tenant-a", "proj-1")
        with self.assertRaises(AuthError):
            self.svc.metrics(user)
        with self.assertRaises(AuthError):
            self.svc.audit_summary(user)


class Writes(Base):
    def test_only_the_owner_changes_a_promise(self):
        token = self.svc.login("tenant-a", "proj-1")
        promise = self.svc.read(token, "commitment-17")
        promise.update(version=4, due_day=18)
        with self.assertRaisesRegex(AuthError, "only the owner"):
            self.svc.write(token, promise, 3)

    def test_outsider_cannot_write_into_the_group(self):
        token = self.svc.login("tenant-a", "outsider-1")
        record = {"id": "casey-1", "version": 1, "kind": "note", "summary": "x", "basis": "inference",
                  "owner": "outsider-1", "audience": "portal-launch-group", "status": "draft"}
        with self.assertRaisesRegex(AuthError, "not part of"):
            self.svc.write(token, record, None)

    def test_overwriting_a_forbidden_record_looks_like_not_found(self):
        token = self.svc.login("tenant-a", "outsider-1")
        record = {"id": "note-eng-1", "version": 2, "kind": "note", "summary": "x", "basis": "inference",
                  "owner": "outsider-1", "audience": "personal:outsider-1", "status": "draft"}
        with self.assertRaises(NotFound):
            self.svc.write(token, record, 1)

    def test_stale_write_is_refused(self):
        token = self.svc.login("tenant-a", "eng-1")
        work = self.svc.read(token, "work-412")
        work.update(version=work["version"] + 1, status="done")
        self.svc.write(token, work, work["version"] - 1)
        with self.assertRaises(ContractError):
            self.svc.write(token, work, work["version"] - 1)

    def test_withdrawn_record_drops_from_views_at_once(self):
        owner = self.svc.login("tenant-a", "eng-1")
        reader = self.svc.login("tenant-a", "prod-1")
        self.assertIn("obs-sprint-move-1", self.svc.list(reader))
        self.svc.view(reader, PROFILES["proj-1"])
        self.svc.withdraw(owner, "obs-sprint-move-1")
        self.assertNotIn("obs-sprint-move-1", self.svc.list(reader))
        self.assertNotIn("obs-sprint-move-1", json.dumps(self.svc.view(reader, PROFILES["proj-1"])))


if __name__ == "__main__":
    unittest.main()
