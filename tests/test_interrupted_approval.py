"""An approval that stops halfway can always be finished, and never counts twice.

Approving writes three files: the contribution, the index, then the proposal's
approval mark. A closed laptop, a chat that ends or a half-finished upload can
stop between any two of them, or leave one out. Each test builds one of those
states from a finished approval, then does what SKILL.md says: look at pending
and approve again.
"""

import json
import unittest
from unittest import mock

from tests.test_everyday_use import Folders


class Interrupted(Folders):
    def setUp(self):
        super().setUp()
        for who in ("dana", "riley"):
            self.start(who)
            self.hub(who, "identify", "--identity", who)
        self.hub("dana", "team-init", *self.team, "--members", "dana,riley", "--publisher", "dana")
        for who in ("dana", "riley"):
            self.hub(who, "join", *self.team)
        self.folder = self.base / "shared" / "launch"
        self.index = self.folder / "index.json"
        self.proposal = self.folder / "proposals" / "riley" / "api.json"
        self.hub("riley", "add", items=[{"id": "api", "kind": "work_item", "summary": "API"}])

    def read(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def share(self, summary):
        self.hub("riley", "share", "api", *self.team, "--summary", summary)

    def pending(self):
        return self.hub("dana", "pending", *self.team)

    def contribution(self, version=1):
        return self.folder / "contributions" / "riley" / f"riley-api@{version}.json"

    def unmark(self):
        doc = self.read(self.proposal)
        self.proposal.write_text(json.dumps(dict(doc, approved_by=None)), encoding="utf-8")

    def assert_finished(self, summary, version=1):
        self.assertEqual(self.pending().strip(), "Nothing waiting.")
        index = self.read(self.index)
        self.assertEqual(index["records"]["riley-api"]["version"], version)
        self.assertEqual(index["conflicts"], [])
        self.assertEqual(len(list((self.folder / "contributions" / "riley").glob("*.json"))), version, "no extra version")
        self.assertEqual(self.read(self.proposal)["approved_by"], "dana")
        self.assertIn(summary, self.hub("dana", "refresh", "--today", "2027-05-01") + json.dumps(self.read(self.contribution(version))))

    def test_stopped_after_the_contribution(self):
        self.share("API, first look")
        self.hub("dana", "approve", str(self.proposal))
        self.unmark()
        self.index.unlink()
        self.hub("dana", "approve", str(self.proposal))
        self.assert_finished("API, first look")

    def test_stopped_before_the_approval_mark(self):
        self.share("API, first look")
        self.hub("dana", "approve", str(self.proposal))
        self.unmark()
        self.hub("dana", "approve", str(self.proposal))
        self.assert_finished("API, first look")

    def test_the_author_changed_the_summary_before_the_retry(self):
        self.share("API, first look")
        self.hub("dana", "approve", str(self.proposal))
        self.index.unlink()
        self.share("API, second look")
        self.hub("dana", "approve", str(self.proposal))
        self.assert_finished("API, second look", version=2)

    def test_only_the_mark_was_saved(self):
        """Uploads can finish in any order, so the proposal can say approved with nothing published."""
        self.share("API, first look")
        self.hub("dana", "approve", str(self.proposal))
        self.contribution().unlink()
        self.index.unlink()
        shown = self.pending()
        self.assertIn(str(self.proposal), shown)
        self.assertIn("wasn't finished", shown)
        self.assertIn("Finished publishing", self.hub("dana", "approve", str(self.proposal)))
        self.assert_finished("API, first look")

    def test_the_contribution_was_not_saved(self):
        self.share("API, first look")
        self.hub("dana", "approve", str(self.proposal))
        self.contribution().unlink()
        for who in ("dana", "riley"):  # nobody's workspace breaks in the meantime
            self.assertIn("riley-api was approved, but its file is missing", self.hub(who, "refresh"))
        self.hub("dana", "approve", str(self.proposal))
        self.assert_finished("API, first look")

    def test_a_damaged_index_is_rebuilt(self):
        for summary in ("API, first look", "API, second look"):
            self.share(summary)
            self.hub("dana", "approve", str(self.proposal))
        self.index.write_text('{"group": "launch", "rec', encoding="utf-8")
        self.assertIn("index.json can't be read", self.refused("riley", "refresh"))
        self.assertIn(str(self.proposal), self.pending())
        self.hub("dana", "approve", str(self.proposal))
        self.assert_finished("API, second look", version=2)

    def test_approving_twice_still_changes_nothing(self):
        self.share("API, first look")
        self.hub("dana", "approve", str(self.proposal))
        before = {p: p.read_bytes() for p in self.folder.rglob("*.json")}
        self.assertIn("Already approved", self.hub("dana", "approve", str(self.proposal)))
        self.assertEqual({p: p.read_bytes() for p in self.folder.rglob("*.json")}, before)

    def test_sharing_the_same_words_again_later_is_a_new_version(self):
        for summary in ("API, first look", "API, second look", "API, first look"):
            self.share(summary)
            self.hub("dana", "approve", str(self.proposal))
        self.assert_finished("API, first look", version=3)

    def test_only_the_publisher_can_finish_one(self):
        self.share("API, first look")
        self.hub("dana", "approve", str(self.proposal))
        self.contribution().unlink()
        self.assertIn("can't approve", self.refused("riley", "approve", str(self.proposal)))


class HalfWrittenFiles(Folders):
    def test_a_stopped_save_keeps_the_old_file(self):
        self.start("me")
        self.hub("me", "add", items=[{"id": "a", "kind": "work_item", "summary": "Export"}])
        before = self.records("me")
        with mock.patch("os.replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_hub("me", "change", items=[{"id": "a", "summary": "Export to CSV"}])
        self.assertEqual(self.records("me"), before)
        out = self.hub("me", "change", items=[{"id": "a", "summary": "Export to CSV"}])
        self.assertEqual(self.records("me")["a"]["summary"], "Export to CSV")
        self.assertNotIn(".tmp", out)
        self.assertEqual(len(self.hub("me", "history", "a").strip().splitlines()), 2)
        self.assertEqual(list((self.base / "me").glob("*.tmp")), [])

    def test_a_file_held_open_by_another_program_is_still_saved(self):
        self.start("me")
        with mock.patch("os.replace", side_effect=PermissionError):
            self.hub("me", "add", items=[{"id": "a", "kind": "work_item", "summary": "Secret export"}])
        self.assertIn("a", self.records("me"))
        self.assertFalse([p for p in (self.base / "me").iterdir() if p.suffix == ".tmp" and p.read_text()], "no copy left behind")


if __name__ == "__main__":
    unittest.main()
