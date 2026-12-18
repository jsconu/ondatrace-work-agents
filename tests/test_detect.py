"""Issue 05: change detection and decision follow-through.

Acceptance: replay the sprint move twice and one conflict appears. Sponsor
approval leaves the customer promise intact.
"""

import copy
import json
import unittest
from pathlib import Path

from core.access import build_model
from core.detect import detect
from core.replay import replay

ACME = Path(__file__).resolve().parent.parent / "examples" / "acme"
MODEL = build_model(json.loads((ACME / "identities.json").read_text()))
BASELINE = json.loads((ACME / "records.json").read_text())["records"]
EVENTS = json.loads((ACME / "events.json").read_text())["events"]
EXPECTED = json.loads((ACME / "expected.json").read_text())


def run(through=None, events=EVENTS, detection=True):
    return replay(BASELINE, events, MODEL, through, detection)


def alerts_for(log, record_id, status):
    return sorted({a["to"] for row in log for a in row["alerts"] if a["record"] == record_id and a["status"] == status})


class DerivedNotWritten(unittest.TestCase):
    def test_fixtures_contain_no_derived_records(self):
        kinds = {u["record"]["kind"] for e in EVENTS for u in e["upserts"]}
        self.assertNotIn("conflict", kinds)
        self.assertNotIn("followup", kinds)

    def test_without_detection_no_conflict_appears(self):
        store, _ = run("ev-1-replay", detection=False)
        self.assertFalse([r for r in store.values() if r["kind"] == "conflict"])

    def test_record_states_match_expected_in_every_phase(self):
        for phase, states in EXPECTED["record_state"].items():
            store, _ = run(EXPECTED["phases"][phase]["after_event"])
            for record_id, fields in states.items():
                for field, value in fields.items():
                    self.assertEqual(store[record_id][field], value, f"{phase} {record_id}.{field}")


class Replay(unittest.TestCase):
    def test_sprint_move_twice_gives_one_conflict(self):
        store, log = run("ev-1-replay")
        conflicts = [r for r in store.values() if r["kind"] == "conflict"]
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["status"], "open")
        second = next(row for row in log if row["event"] == "ev-1-replay")
        self.assertEqual(second["created"], 0)
        self.assertEqual(second["alerts"], [])

    def test_whole_story_replayed_twice_changes_nothing(self):
        once, log_once = run()
        twice, log_twice = run(events=EVENTS + EVENTS)
        self.assertEqual(once, twice)
        alerts_once = [a for row in log_once for a in row["alerts"]]
        alerts_twice = [a for row in log_twice for a in row["alerts"]]
        self.assertEqual(alerts_once, alerts_twice)

    def test_running_detection_again_writes_nothing(self):
        store, _ = run()
        again, alerts = detect(copy.deepcopy(store), 99, MODEL)
        self.assertEqual(again, store)
        self.assertEqual(alerts, [])


class Promise(unittest.TestCase):
    def test_detection_never_writes_a_commitment(self):
        store, _ = run("ev-6")
        self.assertEqual(store["commitment-17"]["version"], 3)
        self.assertEqual(store["commitment-17"]["due_day"], 14)

    def test_confirmed_forecast_keeps_the_conflict_open_with_better_evidence(self):
        store, _ = run("ev-3")
        conflict = store["conflict-commitment-17"]
        self.assertEqual(conflict["status"], "open")
        self.assertEqual(conflict["data"]["evidence_quality"], "high")
        self.assertIn("day 18", conflict["summary"])

    def test_approval_addresses_the_conflict_but_does_not_resolve_it(self):
        store, _ = run("ev-6")
        self.assertEqual(store["conflict-commitment-17"]["status"], "addressed")
        self.assertEqual(store["conflict-commitment-17"]["data"]["addressed_by"], "decision-4")

    def test_customer_answer_resolves_everything(self):
        store, _ = run()
        self.assertEqual(store["conflict-commitment-17"]["status"], "resolved")
        self.assertEqual(store["followup-decision-4-commitment-17"]["status"], "done")
        self.assertEqual(store["decision-4"]["status"], "closed")
        self.assertEqual(store["decision-4"]["data"]["customer_response"], "accepted")

    def test_no_follow_up_before_approval(self):
        store, _ = run("ev-5")
        self.assertNotIn("followup-decision-4-commitment-17", store)

    def test_a_declined_decision_creates_no_follow_up(self):
        events = copy.deepcopy(EVENTS)
        ev6 = next(e for e in events if e["id"] == "ev-6")
        ev6["upserts"] = [u for u in ev6["upserts"] if u["record"]["id"] == "decision-4"]
        ev6["upserts"][0]["record"]["status"] = "rejected"
        store, _ = run("ev-6", events=events)
        self.assertNotIn("followup-decision-4-commitment-17", store)
        self.assertEqual(store["conflict-commitment-17"]["status"], "open")


class Alerts(unittest.TestCase):
    def test_recipients_match_expected(self):
        _, log = run()
        spec = EXPECTED["alerts"]
        self.assertEqual(alerts_for(log, "conflict-commitment-17", "open"), spec["conflict_opened_to"])
        self.assertEqual(alerts_for(log, "followup-decision-4-commitment-17", "open"), spec["followup_opened_to"])
        self.assertEqual(alerts_for(log, "decision-4", "closed"), spec["decision_closed_to"])

    def test_outsider_is_never_alerted(self):
        _, log = run(events=EVENTS + EVENTS)
        for row in log:
            for alert in row["alerts"]:
                self.assertNotIn(alert["to"], EXPECTED["alerts"]["never_to"])

    def test_alerts_only_go_to_readers(self):
        events = copy.deepcopy(EVENTS)
        identities = json.loads((ACME / "identities.json").read_text())
        identities["groups"][0]["members"].remove("eng-1")
        identities["groups"].append({"id": "eng-private", "members": ["eng-1"]})
        model = build_model(identities)
        _, log = replay(BASELINE, events, model, "ev-1-replay")
        self.assertNotIn("eng-1", alerts_for(log, "conflict-commitment-17", "open"))


class Audience(unittest.TestCase):
    def test_conflict_does_not_link_a_forecast_some_readers_cannot_see(self):
        events = copy.deepcopy(EVENTS)
        for event in events:
            for upsert in event["upserts"]:
                if upsert["record"]["id"] == "forecast-412":
                    upsert["record"]["audience"] = "engineering-team"
        store, _ = run("ev-1-replay", events=events)
        self.assertEqual(store["conflict-commitment-17"]["about"], ["commitment-17"])


if __name__ == "__main__":
    unittest.main()
