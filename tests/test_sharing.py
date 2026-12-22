"""Issue 07: pilot approved team sharing.

Acceptance: a private note stays private. An authorized summary reaches the
intended group. A concurrent edit is flagged.
"""

import json
import tempfile
import unittest
from pathlib import Path

from core.access import build_model
from core.contracts import ContractError
from core.replay import replay
from core.sharing import TeamFolder, approve, preview, propose

ACME = Path(__file__).resolve().parent.parent / "examples" / "acme"
MODEL = build_model(json.loads((ACME / "identities.json").read_text()))
BASELINE = json.loads((ACME / "records.json").read_text())["records"]
EVENTS = json.loads((ACME / "events.json").read_text())["events"]
STORE = replay(BASELINE, EVENTS, MODEL, "ev-3")[0]
GROUP = "portal-launch-group"
PUBLISHERS = {GROUP: ["proj-1"]}


def all_text(folder: Path) -> str:
    return "\n".join(p.read_text() for p in folder.rglob("*.json")).lower()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.folder = TeamFolder(self.root, GROUP, MODEL, publisher="proj-1")

    def tearDown(self):
        self.tmp.cleanup()

    def share(self, source_id, author, summary, base=None, shared_id=None):
        proposal = propose(STORE[source_id], author, GROUP, summary, STORE, MODEL, shared_id)
        return self.folder.contribute(approve(proposal, "proj-1", PUBLISHERS), base)


class PrivateStaysPrivate(Base):
    def test_unapproved_proposal_leaves_no_trace(self):
        proposal = propose(STORE["note-eng-1"], "eng-1", GROUP, "Might need review help", STORE, MODEL)
        with self.assertRaisesRegex(ContractError, "only approved"):
            self.folder.contribute(proposal)
        self.assertFalse(self.folder.path.exists())

    def test_private_evidence_is_dropped_from_a_shared_summary(self):
        source = dict(STORE["forecast-412"], evidence=["note-eng-1"])
        store = dict(STORE, **{"forecast-412": source})
        proposal = propose(source, "eng-1", GROUP, "Engineering confirms day 18", store, MODEL)
        self.assertEqual(proposal["dropped"], ["note-eng-1"])
        self.assertNotIn("evidence", proposal["record"])
        self.assertIn("Left out", preview(proposal, MODEL))
        self.folder.contribute(approve(proposal, "proj-1", PUBLISHERS))
        self.folder.publish("proj-1")
        text = all_text(self.folder.path)
        self.assertNotIn("contractor", text)
        published = self.folder.read("prod-1")[0]
        self.assertNotIn("note-eng-1", json.dumps(published))

    def test_outsider_reads_nothing_and_counts_nothing(self):
        self.share("forecast-412", "eng-1", "Engineering confirms day 18")
        self.folder.publish("proj-1")
        self.assertEqual(self.folder.read("outsider-1"), [])
        self.assertEqual(self.folder.conflicts("outsider-1"), [])

    def test_restricted_source_cannot_be_redistributed(self):
        source = dict(STORE["approved-brief-7"], data={"no_redistribute": True})
        with self.assertRaisesRegex(ContractError, "prohibits redistribution"):
            propose(source, "account-owner-2", GROUP, "Brief", STORE, MODEL)

    def test_outsider_cannot_propose_into_the_group(self):
        note = {"id": "casey-note", "version": 1, "kind": "note", "summary": "Budget idea", "basis": "inference",
                "owner": "outsider-1", "audience": "personal:outsider-1", "status": "draft"}
        with self.assertRaisesRegex(ContractError, "not in"):
            propose(note, "outsider-1", GROUP, "Budget idea", {"casey-note": note}, MODEL)

    def test_folder_with_extra_readers_is_refused(self):
        with self.assertRaisesRegex(ContractError, "different set of people"):
            TeamFolder(self.root, GROUP, MODEL, "proj-1",
                       folder_readers=["eng-1", "prod-1", "proj-1", "sponsor-1", "account-owner-2", "outsider-1"])


class SummaryReachesTheGroup(Base):
    def test_preview_names_the_exact_summary_and_audience(self):
        proposal = propose(STORE["forecast-412"], "eng-1", GROUP, "Engineering confirms full delivery on day 18", STORE, MODEL)
        text = preview(proposal, MODEL)
        self.assertIn('"Engineering confirms full delivery on day 18"', text)
        self.assertIn("5 people", text)
        self.assertNotIn("outsider-1", text)
        self.assertIn("only after a publisher for this group approves it", text)

    def test_only_the_groups_publisher_can_approve(self):
        proposal = propose(STORE["forecast-412"], "eng-1", GROUP, "Day 18", STORE, MODEL)
        for who in ("eng-1", "sponsor-1"):
            with self.assertRaisesRegex(ContractError, "can't approve"):
                approve(proposal, who, PUBLISHERS)

    def test_approved_summary_reaches_every_member_after_publish(self):
        self.share("forecast-412", "eng-1", "Engineering confirms full delivery on day 18")
        self.assertEqual(self.folder.read("prod-1"), [], "nothing shows until the publisher publishes")
        report = self.folder.publish("proj-1")
        self.assertEqual(len(report["applied"]), 1)
        for member in ("eng-1", "prod-1", "proj-1", "sponsor-1", "account-owner-2"):
            records = self.folder.read(member)
            self.assertEqual([r["summary"] for r in records], ["Engineering confirms full delivery on day 18"])
            self.assertEqual(records[0]["audience"], GROUP)

    def test_only_the_designated_publisher_writes_the_index(self):
        self.share("forecast-412", "eng-1", "Day 18")
        with self.assertRaisesRegex(ContractError, "only proj-1 publishes"):
            self.folder.publish("sponsor-1")

    def test_publishing_twice_applies_nothing_new(self):
        self.share("forecast-412", "eng-1", "Day 18")
        self.folder.publish("proj-1")
        again = self.folder.publish("proj-1")
        self.assertEqual(again, {"applied": [], "conflicts": []})
        self.assertEqual(len(self.folder.read("prod-1")), 1)

    def test_contributions_are_versioned_per_owner(self):
        path = self.share("forecast-412", "eng-1", "Day 18")
        self.assertEqual(path.relative_to(self.folder.path).as_posix(), "contributions/eng-1/forecast-412-shared@1.json")


class ConcurrentEdit(Base):
    def setUp(self):
        super().setUp()
        self.share("forecast-412", "eng-1", "Engineering confirms day 18")
        self.folder.publish("proj-1")

    def test_two_edits_from_the_same_base_are_flagged(self):
        self.share("forecast-412", "eng-1", "Engineering now says day 17", base=1)
        self.share("forecast-412", "prod-1", "Product hears day 19 from the vendor", base=1, shared_id="forecast-412-shared")
        report = self.folder.publish("proj-1")
        self.assertEqual(len(report["applied"]), 1)
        self.assertEqual(len(report["conflicts"]), 1)
        conflict = report["conflicts"][0]
        self.assertEqual(conflict["record"], "forecast-412-shared")
        self.assertEqual((conflict["based_on"], conflict["current"]), (1, 2))
        self.assertIn("Which should stand?", conflict["question"])

    def test_the_flagged_edit_does_not_overwrite_the_applied_one(self):
        self.share("forecast-412", "eng-1", "Engineering now says day 17", base=1)
        self.share("forecast-412", "prod-1", "Product hears day 19", base=1, shared_id="forecast-412-shared")
        self.folder.publish("proj-1")
        records = self.folder.read("sponsor-1")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["version"], 2)
        self.assertEqual(len(self.folder.conflicts("sponsor-1")), 1)
        self.assertEqual(self.folder.publish("proj-1"), {"applied": [], "conflicts": []}, "a conflict is flagged once")

    def test_an_edit_based_on_the_current_version_applies(self):
        self.share("forecast-412", "eng-1", "Engineering now says day 17", base=1)
        self.folder.publish("proj-1")
        self.share("forecast-412", "prod-1", "Confirmed day 17 with the vendor", base=2, shared_id="forecast-412-shared")
        report = self.folder.publish("proj-1")
        self.assertEqual(report["conflicts"], [])
        self.assertEqual(self.folder.read("eng-1")[0]["version"], 3)


if __name__ == "__main__":
    unittest.main()
