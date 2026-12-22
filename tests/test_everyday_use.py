"""What people do with the workspace day to day, following SKILL.md step by step.

Each test runs the skill's own commands on real files. Every one of them failed
before 0.1.2.
"""

import contextlib
import importlib.util
import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("hub_cli", ROOT / "skills" / "work-hub" / "scripts" / "hub.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)


class Folders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.team = ["--team", str(self.base / "shared"), "--group", "launch"]

    def run_hub(self, who, *args, items=None):
        if items is not None:
            path = self.base / "input.json"
            path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
            args += ("--file", str(path))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--dir", str(self.base / who), *args])
        return code, out.getvalue(), err.getvalue()

    def hub(self, who, *args, items=None):
        code, out, err = self.run_hub(who, *args, items=items)
        self.assertEqual(code, 0, err)
        return out

    def refused(self, who, *args, items=None):
        code, _, err = self.run_hub(who, *args, items=items)
        self.assertEqual(code, 1)
        return err

    def start(self, who, signal=None):
        self.hub(who, "init", "--title", "analyst")
        if signal:
            self.hub(who, "profile", items={
                "id": "my-profile", "identity": "me", "title": "analyst", "confirmed": False,
                "responsibilities": [{"id": "main", "summary": "Main job", "signal": signal, "source": "stated"}],
                "outcomes": [], "sharing": {"private_topics": []}, "layout": {"mode": "full"}})
        self.hub(who, "confirm")

    def records(self, who):
        return {r["id"]: r for r in json.loads((self.base / who / "records.json").read_text(encoding="utf-8"))}

    @staticmethod
    def next_step(text):
        return next(l for l in text.splitlines() if l.startswith("**Next step:**"))

    @staticmethod
    def section(text, title):
        return text.split(f"## {title}\n")[1].split("\n## ")[0]


class Promises(Folders):
    PROMISE = {"id": "recap", "kind": "commitment", "basis": "promise", "summary": "Send Fabrikam the plan",
               "due_date": "2027-05-10", "depends_on": ["plan"]}
    WORK = {"id": "plan", "kind": "work_item", "summary": "Write the plan", "data": {"sprint_end_date": "2027-05-20"}}

    def test_a_promise_saved_without_a_status_is_flagged(self):
        self.start("me")
        self.hub("me", "add", items=[self.WORK, self.PROMISE])
        text = self.hub("me", "refresh", "--today", "2027-05-01")
        self.assertIn("Commitment due 2027-05-10 may not hold", self.section(text, "Needs your action"))
        self.assertIn("Send Fabrikam the plan", self.next_step(text))

    def test_a_promise_already_stored_as_open_starts_working(self):
        self.start("me")
        self.hub("me", "add", items=[self.WORK, self.PROMISE])
        path = self.base / "me" / "records.json"
        path.write_text(path.read_text(encoding="utf-8").replace('"status": "active"', '"status": "open"'), encoding="utf-8")
        text = self.hub("me", "refresh", "--today", "2027-05-01")
        self.assertIn("## Needs your action", text)
        self.assertNotIn("means nothing here", text)

    def test_a_finished_promise_is_quiet(self):
        self.start("me")
        self.hub("me", "add", items=[self.WORK, self.PROMISE])
        self.hub("me", "refresh", "--today", "2027-05-01")
        self.hub("me", "done", "recap", "--today", "2027-05-01")
        self.assertNotIn("## Needs your action", self.hub("me", "refresh", "--today", "2027-05-02"))

    def test_moving_a_promise_needs_an_answer(self):
        self.start("me")
        self.hub("me", "add", items=[dict(self.PROMISE, depends_on=[])])
        before = self.records("me")
        self.assertIn("agreed to the new date", self.refused("me", "change", items=[{"id": "recap", "due_date": "2027-05-20"}]))
        self.assertEqual(self.records("me"), before)

    def test_a_date_they_agreed_to_moves_the_promise(self):
        self.start("me")
        self.hub("me", "add", items=[dict(self.PROMISE, depends_on=[])])
        self.hub("me", "change", "--agreed", "yes", items=[{"id": "recap", "due_date": "2027-05-20"}])
        self.assertEqual(self.records("me")["recap"]["due_date"], "2027-05-20")
        self.assertNotIn("## Needs your action", self.hub("me", "refresh", "--today", "2027-05-01"))

    def test_a_date_they_did_not_agree_to_keeps_the_promise_and_warns(self):
        self.start("me")
        self.hub("me", "add", items=[dict(self.PROMISE, depends_on=[])])
        said = self.hub("me", "change", "--agreed", "no", items=[{"id": "recap", "due_date": "2027-05-20"}])
        self.assertIn("The promise stays at 2027-05-10", said)
        self.assertEqual(self.records("me")["recap"]["due_date"], "2027-05-10")
        text = self.hub("me", "refresh", "--today", "2027-05-01")
        self.assertIn("The current forecast is 2027-05-20", self.section(text, "Needs your action"))
        # Once they agree, the warning goes away.
        self.hub("me", "change", "--agreed", "yes", items=[{"id": "recap", "due_date": "2027-05-20"}])
        self.assertNotIn("## Needs your action", self.hub("me", "refresh", "--today", "2027-05-02"))

    def test_a_follow_up_promise_is_treated_the_same(self):
        self.start("me")
        self.hub("me", "add", items=[self.WORK, dict(self.PROMISE, kind="followup")])
        self.assertIn("## Needs your action", self.hub("me", "refresh", "--today", "2027-05-01"))


class Statuses(Folders):
    def test_an_unknown_status_is_refused_with_the_allowed_ones(self):
        self.start("me")
        error = self.refused("me", "add", items=[{"id": "a", "kind": "work_item", "summary": "A", "status": "finished-ish"}])
        self.assertIn("in_progress", error)
        self.assertIn("done", error)

    def test_everyday_spelling_is_accepted(self):
        self.start("me")
        self.hub("me", "add", items=[{"id": "a", "kind": "work_item", "summary": "A", "status": "In progress"}])
        self.assertEqual(self.records("me")["a"]["status"], "in_progress")

    def test_a_stored_unknown_status_stays_visible_with_a_note(self):
        self.start("me")
        self.hub("me", "add", items=[{"id": "a", "kind": "work_item", "summary": "Fix the export"}])
        path = self.base / "me" / "records.json"
        path.write_text(path.read_text(encoding="utf-8").replace('"open"', '"wip"'), encoding="utf-8")
        text = self.hub("me", "refresh", "--today", "2027-05-01")
        self.assertIn("Fix the export", self.next_step(text))
        self.assertIn('"Fix the export" has the status "wip"', self.section(text, "Worth checking"))


class WhatChanged(Folders):
    def test_a_change_made_after_the_mornings_refresh_shows_the_same_day(self):
        self.start("me")
        self.hub("me", "add", "--today", "2027-05-01", items=[{"id": "a", "kind": "work_item", "summary": "Export", "due_date": "2027-05-10"}])
        self.hub("me", "refresh", "--today", "2027-05-01")
        self.hub("me", "add", "--today", "2027-05-01", items=[{"id": "b", "kind": "work_item", "summary": "Import"}])
        self.hub("me", "change", "--today", "2027-05-01", items=[{"id": "a", "due_date": "2027-05-20"}])
        for _ in range(2):  # asking twice loses nothing
            changed = self.section(self.hub("me", "refresh", "--today", "2027-05-01"), "What changed?")
            self.assertIn("Import", changed)
            self.assertIn("Due date moved from 2027-05-10 to 2027-05-20.", changed)
        # The next day they've already seen it.
        self.assertIn("What changed?: no changes", self.hub("me", "refresh", "--today", "2027-05-02"))

    def test_the_first_refresh_after_updating_lists_nothing_as_changed(self):
        self.start("me")
        self.hub("me", "add", "--today", "2027-05-02", items=[{"id": "a", "kind": "work_item", "summary": "Export"}])
        (self.base / "me" / "state.json").write_text('{"last_refresh": "2027-05-01"}', encoding="utf-8")
        self.assertIn("What changed?: no changes", self.hub("me", "refresh", "--today", "2027-05-03"))

    def test_history_is_private_and_optional(self):
        self.start("me")
        self.hub("me", "add", items=[{"id": "a", "kind": "work_item", "summary": "Export"}])
        self.hub("me", "change", items=[{"id": "a", "summary": "Export to CSV"}])
        self.assertIn("Export (open)", self.hub("me", "history", "a"))
        (self.base / "me" / "history.json").unlink()
        self.assertEqual(self.hub("me", "history", "a").strip(), "- now: Export to CSV (open)")
        self.hub("me", "refresh")


class NextStep(Folders):
    def test_order_is_promise_decision_overdue_soonest_undated(self):
        self.start("me", "coordinate_teams")
        self.hub("me", "add", items=[
            {"id": "someday", "kind": "work_item", "summary": "Tidy the wiki"},
            {"id": "soon", "kind": "work_item", "summary": "Draft the agenda", "due_date": "2027-05-09"},
            {"id": "late", "kind": "work_item", "summary": "Send the invoice", "due_date": "2027-04-12"},
            {"id": "pick", "kind": "decision", "summary": "Pick a vendor"},
            Promises.WORK, Promises.PROMISE])
        for finished, expected in ((None, "Send Fabrikam the plan"), ("recap", "Pick a vendor"), ("pick", "Send the invoice"),
                                   ("late", "Draft the agenda"), ("soon", "Write the plan"), ("plan", "Tidy the wiki")):
            if finished:
                self.hub("me", "done", finished, "--today", "2027-05-01")
            with self.subTest(finished=finished):
                self.assertIn(expected, self.next_step(self.hub("me", "refresh", "--today", "2027-05-01")))

    def test_overdue_work_is_never_nothing_needs_you(self):
        self.start("me")
        self.hub("me", "add", items=[{"id": "late", "kind": "work_item", "summary": "Send the invoice", "due_date": "2027-04-12"}])
        text = self.hub("me", "refresh", "--today", "2027-05-01")
        self.assertIn("Send the invoice (overdue since 2027-04-12)", self.next_step(text))
        self.assertIn("- Send the invoice", text, "it's also listed")

    def test_an_escalated_decision_with_only_a_due_date_does_not_crash(self):
        self.start("me", "own_business_outcomes")
        self.hub("me", "add", items=[{"id": "vendor", "kind": "decision", "summary": "Pick a vendor",
                                      "due_date": "2027-05-09", "data": {"escalated": True}}])
        self.assertIn("Pick a vendor", self.hub("me", "refresh", "--today", "2027-05-01"))

    def test_the_brief_shows_five_and_says_how_many_more(self):
        self.start("me")
        self.hub("me", "add", items=[Promises.WORK] + [dict(Promises.PROMISE, id=f"p{n}", summary=f"Promise {n}") for n in range(9)])
        brief = self.hub("me", "refresh", "--brief", "--today", "2027-05-01")
        shown = brief.split("Needs your action:")[1].split("\n\n")[0]
        self.assertEqual(shown.count("Commitment due"), 5)
        self.assertIn("And 4 more in your workspace.", shown)
        full = (self.base / "me" / "hub.md").read_text(encoding="utf-8")
        self.assertEqual(self.section(full, "Needs your action").count("Commitment due"), 9)


class Teams(Folders):
    def setUp(self):
        super().setUp()
        for who in ("dana", "riley"):
            self.start(who)
        # Exactly what team-setup.md says, starting from a workspace set up without a name.
        self.hub("dana", "identify", "--identity", "dana")
        self.hub("dana", "team-init", *self.team, "--members", "dana,riley", "--publisher", "dana")
        self.hub("dana", "join", *self.team)
        self.hub("riley", "identify", "--identity", "riley")
        self.hub("riley", "join", *self.team)

    def share(self, who, record):
        self.hub(who, "share", record, *self.team, "--summary", f"{record} for the launch")
        return next(p for p in (self.base / "shared" / "launch" / "proposals" / who).glob("*.json") if p.stem.endswith(record))

    def test_setup_explains_the_missing_name(self):
        self.start("sam")
        self.assertIn("run identify", self.refused("sam", "team-init", *self.team, "--members", "sam", "--publisher", "sam"))
        self.assertIn("run identify", self.refused("sam", "join", *self.team))

    def test_the_name_is_fixed_after_joining(self):
        self.assertIn("can't change", self.refused("dana", "identify", "--identity", "dee"))

    def test_a_duplicate_blocks_only_its_own_item(self):
        self.hub("riley", "add", items=[{"id": "api", "kind": "work_item", "summary": "API"},
                                        {"id": "docs", "kind": "work_item", "summary": "Docs"}])
        api, docs = self.share("riley", "api"), self.share("riley", "docs")
        copy = api.with_name(api.stem + "-LAPTOP.json")
        shutil.copy(api, copy)
        waiting = [l for l in self.hub("dana", "pending", *self.team).splitlines() if l and not l.startswith(" ")]
        self.assertEqual(sorted(waiting), sorted([str(api), str(docs)]), "the copy isn't offered")
        self.assertIn("duplicate file", self.refused("dana", "approve", str(api)))
        self.assertIn("duplicate file", self.refused("dana", "approve", str(copy)))
        self.hub("dana", "approve", str(docs))
        self.assertIn(copy.name, self.hub("dana", "refresh"))
        copy.unlink()
        self.hub("dana", "approve", str(api))

    def test_a_copy_of_an_approved_version_is_reported(self):
        self.hub("riley", "add", items=[{"id": "api", "kind": "work_item", "summary": "API"}])
        self.hub("dana", "approve", str(self.share("riley", "api")))
        original = next((self.base / "shared" / "launch" / "contributions" / "riley").glob("*.json"))
        copy = original.with_name(original.stem + "-LAPTOP.json")
        shutil.copy(original, copy)
        self.assertIn(copy.name, self.hub("riley", "refresh"))

    def test_the_author_is_not_told_their_shared_copy_is_a_duplicate(self):
        self.hub("riley", "add", items=[{"id": "api", "kind": "work_item", "summary": "Public payments API rollout"}])
        self.hub("riley", "share", "api", *self.team, "--summary", "Public payments API rollout")
        self.hub("dana", "approve", str(next((self.base / "shared").rglob("proposals/riley/*.json"))))
        self.assertNotIn("same thing", self.hub("riley", "refresh"))

    def test_index_paths_are_the_same_on_every_computer(self):
        self.hub("riley", "add", items=[{"id": "api", "kind": "work_item", "summary": "API"}])
        self.hub("dana", "approve", str(self.share("riley", "api")))
        index = self.base / "shared" / "launch" / "index.json"
        doc = json.loads(index.read_text(encoding="utf-8"))
        self.assertTrue(all("\\" not in p for p in doc["applied"]))
        # An index written on Windows by an earlier version still counts as applied.
        doc["applied"] = [p.replace("/", "\\") for p in doc["applied"]]
        index.write_text(json.dumps(doc), encoding="utf-8")
        self.hub("riley", "add", items=[{"id": "docs", "kind": "work_item", "summary": "Docs"}])
        self.hub("dana", "approve", str(self.share("riley", "docs")))
        self.assertEqual(json.loads(index.read_text(encoding="utf-8"))["conflicts"], [])

    def test_a_change_to_work_my_promise_depends_on_is_reported(self):
        self.hub("riley", "add", items=[{"id": "api", "kind": "work_item", "summary": "API", "data": {"sprint_end_date": "2027-05-02"}},
                                        {"id": "other", "kind": "work_item", "summary": "Unrelated"}])
        send = lambda: self.hub("riley", "share", "api", *self.team, "--summary", "API", "--field", "sprint_end_date")
        send()
        self.hub("dana", "approve", str(next((self.base / "shared").rglob("proposals/riley/*api.json"))))
        self.hub("dana", "approve", str(self.share("riley", "other")))
        self.hub("dana", "add", items=[{"id": "launch", "kind": "commitment", "summary": "Launch", "due_date": "2027-05-30",
                                        "depends_on": ["riley-api"]}])
        self.hub("dana", "refresh", "--today", "2027-05-01")
        self.hub("riley", "change", items=[{"id": "api", "data": {"sprint_end_date": "2027-05-09"}},
                                           {"id": "other", "summary": "Unrelated, renamed"}])
        send()
        self.hub("dana", "approve", str(next((self.base / "shared").rglob("proposals/riley/*api.json"))))
        self.hub("dana", "approve", str(self.share("riley", "other")))
        text = self.hub("dana", "refresh", "--today", "2027-05-02")
        self.assertIn("Finish date moved from 2027-05-02 to 2027-05-09.", self.section(text, "What changed?"))
        self.assertNotIn("other for the launch", text)

    def test_a_path_that_is_not_a_proposal_is_refused_plainly(self):
        self.assertIn("pending lists", self.refused("dana", "approve", "x.json"))


class Layouts(Folders):
    def test_a_saved_layout_naming_a_removed_section_still_works(self):
        self.start("me", "coordinate_teams")
        path = self.base / "me" / "profile.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["layout"].update(removed=["status_draft"], order=["idea_intake", "my_next_actions"])
        path.write_text(json.dumps(doc), encoding="utf-8")
        text = self.hub("me", "refresh")
        self.assertNotIn("Status draft", text)
        self.assertNotIn("Idea intake", text)
        self.hub("me", "edit", "move", "decision_log", "--position", "0")

    def test_every_module_lists_something(self):
        """A section with no rule for what it shows would always look empty."""
        source = (ROOT / "core" / "views.py").read_text(encoding="utf-8")
        registry = json.loads((ROOT / "modules" / "registry.json").read_text(encoding="utf-8"))
        for module in registry["modules"]:
            self.assertRegex(source, re.escape(f'"{module}"'), module)


class Wording(Folders):
    def test_people_see_workspace(self):
        self.start("me")
        text = self.hub("me", "refresh") + self.hub("me", "refresh", "--brief") + self.hub("me", "preview")
        self.assertIsNone(re.search(r"\bhubs?\b(?!\.md)", re.sub(r"\S*[\\/]\S*", "", text), re.I))


if __name__ == "__main__":
    unittest.main()
