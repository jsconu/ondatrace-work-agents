"""Issue 01: the Acme story, specified before implementation.

Acceptance: four distinct actions, one commitment and an excluded viewer.
"""

import json
import unittest
from pathlib import Path

from core.access import build_model, counts, search, visible_records
from core.replay import replay
from core.validate import validate_scenario

ACME = Path(__file__).resolve().parent.parent / "examples" / "acme"


def load(name):
    return json.loads((ACME / name).read_text())


IDENTITIES = load("identities.json")
MODEL = build_model(IDENTITIES)
BASELINE = load("records.json")["records"]
EVENTS = load("events.json")["events"]
EXPECTED = load("expected.json")
GROUP = set(next(g for g in IDENTITIES["groups"] if g["id"] == "portal-launch-group")["members"])


def state_after(phase):
    through = EXPECTED["phases"][phase]["after_event"]
    if through is None:
        return {r["id"]: r for r in BASELINE}
    store, _ = replay(BASELINE, EVENTS, MODEL, through)
    return store


class Scenario(unittest.TestCase):
    def test_whole_scenario_validates(self):
        self.assertEqual(validate_scenario(ACME), [])

    def test_five_demo_viewers_and_one_actor(self):
        viewers = [i["id"] for i in IDENTITIES["identities"] if i["demo_viewer"]]
        self.assertEqual(sorted(viewers), ["eng-1", "outsider-1", "prod-1", "proj-1", "sponsor-1"])

    def test_one_commitment_is_the_center_of_the_story(self):
        commitments = [r for r in BASELINE if r["kind"] == "commitment"]
        self.assertEqual([c["id"] for c in commitments], ["commitment-17"])
        self.assertEqual(commitments[0]["due_day"], 14)


class Access(unittest.TestCase):
    def test_visible_records_match_the_hand_written_lists(self):
        for phase, spec in EXPECTED["access"].items():
            store = state_after(phase)
            for identity in MODEL["identities"]:
                if identity in GROUP:
                    want = sorted(spec["group_members"] + spec["personal_extra"].get(identity, []))
                else:
                    want = []
                got = [r["id"] for r in visible_records(identity, store, MODEL)]
                self.assertEqual(got, want, f"{phase}/{identity}")

    def test_excluded_viewer_sees_no_trace_of_acme(self):
        spec = EXPECTED["outsider"]
        for phase in EXPECTED["phases"]:
            store = state_after(phase)
            who = spec["identity"]
            self.assertEqual(visible_records(who, store, MODEL), [])
            self.assertEqual(counts(who, store, MODEL), spec["counts"])
            for term, hits in spec["search_hits"].items():
                self.assertEqual(len(search(who, store, MODEL, term)), hits, f"{phase}: {term}")

    def test_private_note_stays_private(self):
        spec = EXPECTED["private_note"]
        store = state_after("customer_confirmed")
        readers = [i for i in MODEL["identities"] if spec["record"] in [r["id"] for r in visible_records(i, store, MODEL)]]
        self.assertEqual(readers, spec["visible_to"])

    def test_private_note_text_appears_in_no_shared_record(self):
        store = state_after("customer_confirmed")
        note_text = store["note-eng-1"]["summary"].lower()
        for record in store.values():
            if record["audience"] != "personal:eng-1":
                self.assertNotIn(note_text, json.dumps(record).lower())
                self.assertNotIn("contractor", json.dumps(record).lower())

    def test_a_title_unlocks_nothing(self):
        store = state_after("customer_confirmed")
        outsider_roles = {i["id"]: i["role"] for i in IDENTITIES["identities"]}
        self.assertEqual(outsider_roles["sponsor-1"], "executive sponsor")
        self.assertNotIn("note-eng-1", [r["id"] for r in visible_records("sponsor-1", store, MODEL)])


class Views(unittest.TestCase):
    def test_four_distinct_actions_at_the_opening(self):
        views = EXPECTED["views"]["opening"]
        action_ids = [views[i]["action"]["id"] for i in ("eng-1", "prod-1", "proj-1")]
        escalated = EXPECTED["views"]["escalated"]["sponsor-1"]["action"]["id"]
        all_actions = action_ids + [escalated]
        self.assertEqual(len(all_actions), 4)
        self.assertEqual(len(set(all_actions)), 4)

    def test_every_action_and_highlight_targets_a_record_that_viewer_can_read(self):
        for phase, views in EXPECTED["views"].items():
            store = state_after(phase)
            for identity, view in views.items():
                readable = {r["id"] for r in visible_records(identity, store, MODEL)}
                if view.get("action"):
                    self.assertIn(view["action"]["target"], readable, f"{phase}/{identity} action")
                for highlight in view["highlights"]:
                    self.assertIn(highlight["record"], readable, f"{phase}/{identity} highlight")
                for decision in view.get("decisions_due", []):
                    self.assertIn(decision, readable, f"{phase}/{identity} decision")

    def test_sponsor_sees_no_decision_until_escalation(self):
        self.assertEqual(EXPECTED["views"]["opening"]["sponsor-1"]["decisions_due"], [])
        self.assertEqual(EXPECTED["views"]["escalated"]["sponsor-1"]["decisions_due"], ["decision-4"])
        self.assertNotIn("decision-4", state_after("opening"))
        self.assertIn("decision-4", state_after("escalated"))

    def test_decision_card_shows_what_the_sponsor_needs(self):
        card = EXPECTED["views"]["escalated"]["sponsor-1"]["decision_card_shows"]
        self.assertEqual(card, ["deadline", "options", "affected_objective", "recommendation"])
        decision = state_after("escalated")["decision-4"]
        self.assertIn("deadline_day", decision["data"])
        self.assertIn("options", decision["data"])
        self.assertIn("recommendation", decision["data"])
        self.assertIn("objective-3", decision["supports"])


class Loop(unittest.TestCase):
    def test_replaying_the_sprint_move_creates_nothing_new(self):
        spec = EXPECTED["replay"]
        _, log = replay(BASELINE, EVENTS, MODEL, "ev-1-replay")
        deliveries = [row for row in log if row["event"] in (spec["event"], "ev-1-replay")]
        self.assertEqual(len(deliveries), spec["times_delivered"])
        self.assertTrue(deliveries[0]["applied"])
        self.assertEqual(deliveries[1]["created"], spec["records_created_by_second_delivery"])
        self.assertFalse(deliveries[1]["applied"])

    def test_exactly_one_conflict_after_the_replay(self):
        store = state_after("opening")
        conflicts = [r for r in store.values() if r["kind"] == "conflict" and r["status"] == "open"]
        self.assertEqual(len(conflicts), EXPECTED["replay"]["open_conflicts_after_opening"])
        self.assertTrue(conflicts[0]["data"]["question"])
        self.assertEqual(conflicts[0]["owner"], "account-owner-2")

    def test_a_newer_forecast_does_not_replace_the_promise(self):
        for phase, states in EXPECTED["record_state"].items():
            store = state_after(phase)
            for record_id, want in states.items():
                for field, value in want.items():
                    self.assertEqual(store[record_id][field], value, f"{phase}/{record_id}.{field}")

    def test_sponsor_approval_leaves_the_customer_promise_intact(self):
        before = state_after("opening")["commitment-17"]
        after = state_after("resolved")["commitment-17"]
        self.assertEqual(before, after)
        self.assertEqual(state_after("resolved")["decision-4"]["status"], "awaiting_customer_confirmation")

    def test_promise_changes_only_when_the_account_owner_records_the_response(self):
        events_that_touch_commitment = [
            e["id"] for e in EVENTS if any(u["record"]["id"] == "commitment-17" for u in e["upserts"])
        ]
        self.assertEqual(events_that_touch_commitment, ["ev-7"])
        ev7 = next(e for e in EVENTS if e["id"] == "ev-7")
        self.assertEqual(ev7["actor"], "account-owner-2")

    def test_forecasts_observations_and_decisions_stay_distinct(self):
        store = state_after("customer_confirmed")
        self.assertEqual(store["obs-sprint-move-1"]["basis"], "observed")
        self.assertEqual(store["forecast-412"]["basis"], "forecast")
        self.assertEqual(store["commitment-17"]["basis"], "promise")
        self.assertEqual(store["decision-4"]["basis"], "decision")
        self.assertEqual(store["conflict-commitment-17"]["basis"], "inference")

    def test_nothing_leaves_the_system(self):
        for event in EVENTS:
            self.assertEqual(event["external_writes"], EXPECTED["invariants"]["external_writes"])
            self.assertEqual(event["outbound_messages"], EXPECTED["invariants"]["outbound_messages"])
        self.assertEqual(EXPECTED["invariants"]["ticket_edits"], [])


if __name__ == "__main__":
    unittest.main()
