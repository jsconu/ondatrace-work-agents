"""The workspace pipeline, tested in-process through the memory adapters."""

import json
import unittest
from pathlib import Path

from core.contracts import ContractError
from core.workspace import MemoryPersonal, MemoryTeam, Workspace

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = json.loads((ROOT / "modules" / "registry.json").read_text())
TODAY = "2027-01-10"


def profile(identity, signal, scope=()):
    return {"id": "p", "identity": identity, "title": identity, "confirmed": True,
            "responsibilities": [{"id": "r", "summary": signal, "signal": signal, "source": "stated", "scope": list(scope)}],
            "sharing": {"private_topics": []}, "layout": {"mode": "full"}}


def render(view, title):
    return json.dumps(view)


class TeamFlow(unittest.TestCase):
    def setUp(self):
        self.team = MemoryTeam("launch", ["proj-1", "eng-1"], publisher="proj-1")
        self.proj = Workspace(MemoryPersonal(profile("proj-1", "coordinate_teams", ["objective-launch"])), [self.team], REGISTRY)
        self.eng = Workspace(MemoryPersonal(profile("eng-1", "build_in_iterations")), [self.team], REGISTRY)
        self.outsider = Workspace(MemoryPersonal(profile("outsider-1", "run_operations")), [], REGISTRY)
        self.eng.add([{"id": "work-api", "kind": "work_item", "summary": "Public API", "status": "in_sprint",
                       "data": {"sprint_end_date": "2027-02-20"}},
                      {"id": "note-1", "kind": "note", "summary": "Vendor worry", "basis": "inference"}], TODAY)
        self.proj.add([{"id": "promise", "kind": "commitment", "basis": "promise", "status": "active",
                        "summary": "Customer launch", "due_date": "2027-02-10", "depends_on": ["eng-1-work-api"]}], TODAY)

    def share_and_approve(self, who, record, summary, fields=()):
        handle, text = who.share(record, self.team, summary, fields)
        self.proj.approve(self.team, handle)
        return text

    def test_nothing_crosses_before_approval(self):
        self.eng.share("work-api", self.team, "Public API", ["sprint_end_date"])
        _, view, _ = self.proj.refresh(TODAY, render)
        self.assertNotIn("eng-1-work-api", view["records"])

    def test_approved_work_flags_a_private_promise_and_suggests_sharing_it(self):
        self.share_and_approve(self.eng, "work-api", "Public API", ["sprint_end_date"])
        text, view, alerts = self.proj.refresh(TODAY, render)
        self.assertEqual(view["action"]["id"], "verify_forecast_find_owner_draft_decision_request")
        self.assertIn("who can't see your promise", text)
        self.assertEqual({a["role"] for a in alerts if a["record"] == "conflict-promise"}, {"act"})

    def test_sharing_the_promise_reaches_the_engineer(self):
        self.share_and_approve(self.eng, "work-api", "Public API", ["sprint_end_date"])
        self.share_and_approve(self.proj, "promise", "Customer launch on Feb 10")
        _, view, alerts = self.eng.refresh(TODAY, render)
        self.assertEqual(view["action"]["id"], "confirm_earliest_feasible_date_or_request_help")
        self.assertIn("conflict-proj-1-promise", [a["record"] for a in alerts])

    def test_private_records_and_outsiders_stay_out(self):
        self.share_and_approve(self.eng, "work-api", "Public API", ["sprint_end_date"])
        _, view, _ = self.proj.refresh(TODAY, render)
        self.assertNotIn("note-1", json.dumps(view))
        _, outside, _ = self.outsider.refresh(TODAY, render)
        self.assertEqual(outside["records_visible"], 0)
        self.assertEqual(self.team.read("outsider-1", None), [])

    def test_only_the_publisher_approves(self):
        handle, _ = self.eng.share("work-api", self.team, "Public API")
        with self.assertRaisesRegex(ContractError, "can't approve"):
            self.eng.approve(self.team, handle)
        self.proj.approve(self.team, handle)
        self.assertIn("Already approved", self.proj.approve(self.team, handle))

    def test_id_collisions_are_reported_not_silently_dropped(self):
        self.share_and_approve(self.eng, "work-api", "Public API")
        self.proj.add([{"id": "eng-1-work-api", "kind": "note", "summary": "My own note with a clashing name"}], TODAY)
        text, view, _ = self.proj.refresh(TODAY, render)
        self.assertIn("is hidden because one of yours is also named eng-1-work-api", text)

    def test_refresh_needs_a_confirmed_profile(self):
        draft = profile("x", "run_operations")
        draft["confirmed"] = False
        with self.assertRaisesRegex(ContractError, "confirm the profile"):
            Workspace(MemoryPersonal(draft), [], REGISTRY).refresh(TODAY, render)

    def test_what_changed_tracks_the_last_refresh(self):
        self.eng.refresh(TODAY, render)
        self.eng.add([{"id": "work-new", "kind": "work_item", "summary": "New work"}], "2027-01-11")
        _, view, _ = self.eng.refresh("2027-01-11", render)
        changed = next(m for m in view["modules"] if m["type"] == "what_changed")
        self.assertEqual([i["record"] for i in changed["items"]], ["work-new"])


class ConflictCopies(unittest.TestCase):
    def test_common_sync_conflict_names_are_recognized(self):
        import tempfile
        from core.workspace import conflict_copies
        with tempfile.TemporaryDirectory() as d:
            for name in ["records.json", "eng-1-work-api@2.json", "index-LAPTOP-7.json", "index (1).json",
                         "records (Justin's conflicted copy 2027-01-08).json", "members.json"]:
                (Path(d) / name).write_text("{}")
            self.assertEqual(sorted(p.name for p in conflict_copies(d)),
                             ["index (1).json", "index-LAPTOP-7.json", "records (Justin's conflicted copy 2027-01-08).json"])


if __name__ == "__main__":
    unittest.main()
