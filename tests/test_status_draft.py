"""The status draft: right for its readers, honest about what isn't known, and never sent."""

import unittest

from tests.test_everyday_use import Folders


class ForMyself(Folders):
    def setUp(self):
        super().setUp()
        self.start("me", "coordinate_teams")

    def draft(self, *args, today="2027-05-08"):
        return self.hub("me", "status-draft", "--today", today, *args)

    def test_each_item_lands_under_one_heading(self):
        self.hub("me", "add", "--today", "2027-04-01", items=[
            {"id": "plan", "kind": "work_item", "summary": "Write the plan", "data": {"sprint_end_date": "2027-05-20"}},
            {"id": "promise", "kind": "commitment", "summary": "Send Fabrikam the plan", "due_date": "2027-05-10", "depends_on": ["plan"]},
            {"id": "overdue", "kind": "commitment", "summary": "Send Contoso the quote", "due_date": "2027-05-02"},
            {"id": "vendor", "kind": "decision", "summary": "Pick a vendor", "due_date": "2027-05-12"},
            {"id": "kickoff", "kind": "work_item", "summary": "Run the kickoff"},
            {"id": "old", "kind": "work_item", "summary": "Close last year's books"},
            {"id": "agenda", "kind": "work_item", "summary": "Draft the agenda", "due_date": "2027-05-15"},
            {"id": "faraway", "kind": "work_item", "summary": "Plan the offsite", "due_date": "2027-09-01"},
            {"id": "legal", "kind": "followup", "summary": "Contract wording", "data": {"waiting_on": "Priya in legal"}},
            {"id": "undated", "kind": "commitment", "summary": "Share the roadmap"},
            {"id": "diary", "kind": "note", "summary": "Private worry about the budget"}])
        self.hub("me", "done", "old", "--today", "2027-04-20")
        self.hub("me", "done", "kickoff", "--today", "2027-05-05")
        text = self.draft()
        self.assertIn("2 of 3 open promises are at risk or late. 1 decision is needed.", text)
        for heading, wanted in {
            "At risk": ["Send Contoso the quote. Promised for 2027-05-02 and not finished.", "Send Fabrikam the plan. Commitment due 2027-05-10 may not hold"],
            "Decisions needed": ["Pick a vendor. Needed by 2027-05-12."],
            "Finished": ["Run the kickoff. Done 2027-05-05."],
            "Coming up": ["Draft the agenda. Due 2027-05-15.", "Write the plan. Planned to finish 2027-05-20."],
            "Waiting on others": ["Contract wording. Waiting on Priya in legal."],
            "Check before sending": ["Share the roadmap. No date yet."],
        }.items():
            lines = [l for l in self.section(text, heading).splitlines() if l.startswith("- ")]
            self.assertEqual(len(lines), len(wanted), heading)
            for line, start in zip(lines, wanted):
                self.assertIn(start, line)
        for left_out in ("last year's books", "offsite", "Private worry"):
            self.assertNotIn(left_out, text)
        self.assertIn("Read it before you send it", text)

    def test_the_period_can_be_changed(self):
        self.hub("me", "add", "--today", "2027-04-01", items=[{"id": "old", "kind": "work_item", "summary": "Close the books"}])
        self.hub("me", "done", "old", "--today", "2027-04-20")
        self.assertNotIn("Close the books", self.draft())
        self.assertIn("Close the books. Done 2027-04-20.", self.draft("--since", "2027-04-15"))
        self.assertIn("isn't a date", self.refused("me", "status-draft", "--since", "last week"))

    def test_it_never_says_all_is_well(self):
        self.hub("me", "add", items=[{"id": "p", "kind": "commitment", "summary": "Send the plan", "due_date": "2027-05-20"}])
        text = self.draft()
        self.assertIn("Nothing recorded here puts an open promise at risk.", text)
        self.assertNotRegex(text.lower(), r"on track|green")
        self.start("empty")
        self.assertIn("No open promises are recorded. Nothing was finished in this period", self.hub("empty", "status-draft"))

    def test_the_summary_reads_naturally(self):
        promise = {"kind": "commitment", "summary": "Send it", "due_date": "2027-05-01"}
        self.hub("me", "add", items=[dict(promise, id="a")])
        self.assertIn("The one open promise is at risk or late.", self.draft())
        self.hub("me", "add", items=[dict(promise, id="b", due_date="2027-05-15")])
        self.assertIn("1 of 2 open promises is at risk or late.", self.draft())

    def test_a_forecast_is_not_written_as_a_promise(self):
        self.hub("me", "add", items=[
            {"id": "work", "kind": "work_item", "summary": "Build the export"},
            {"id": "f", "kind": "forecast", "basis": "forecast", "summary": "Export forecast", "about": ["work"],
             "data": {"full_delivery_date": "2027-05-14"}}])
        self.assertIn("Build the export. Expected 2027-05-14, not confirmed.", self.draft())
        self.hub("me", "change", items=[{"id": "f", "status": "confirmed"}])
        self.assertIn("Build the export. Confirmed for 2027-05-14.", self.draft())

    def test_it_writes_nothing(self):
        self.hub("me", "add", items=[{"id": "a", "kind": "work_item", "summary": "Export"}])
        before = {p: p.read_bytes() for p in (self.base / "me").iterdir()}
        self.assertNotIn("CHANGED_FILES_JSON", self.draft())
        self.assertEqual({p: p.read_bytes() for p in (self.base / "me").iterdir()}, before)

    def test_the_section_is_on_the_page_and_can_be_added_to_any_job(self):
        self.hub("me", "add", items=[{"id": "p", "kind": "commitment", "summary": "Send the plan", "due_date": "2027-05-20"}])
        page = self.hub("me", "refresh", "--today", "2027-05-08")
        self.assertIn("- Send the plan (promise). Coming up. Promised for 2027-05-20.".replace("(promise)", "(observed)"),
                      self.section(page, "Status draft"))
        self.start("other", "run_operations")
        self.assertNotIn("Status draft", self.hub("other", "refresh"))
        self.hub("other", "edit", "missing_work", "status_draft")
        self.hub("other", "confirm")
        self.assertIn("Status draft: nothing to report yet", self.hub("other", "refresh"))


class ForATeam(Folders):
    def setUp(self):
        super().setUp()
        for who in ("dana", "riley"):
            self.start(who, "coordinate_teams")
            self.hub(who, "identify", "--identity", who)
        self.hub("dana", "team-init", *self.team, "--members", "dana,riley", "--publisher", "dana")
        for who in ("dana", "riley"):
            self.hub(who, "join", *self.team)
        self.hub("riley", "add", items=[{"id": "api", "kind": "work_item", "summary": "API, blocked by Sam's leave",
                                         "data": {"sprint_end_date": "2027-05-20"}}])
        self.hub("riley", "share", "api", *self.team, "--summary", "Payments API", "--field", "sprint_end_date")
        self.approve("riley")
        self.hub("dana", "add", items=[{"id": "launch", "kind": "commitment", "summary": "Launch for Contoso at a discount",
                                        "due_date": "2027-05-12", "depends_on": ["riley-api"]}])

    def approve(self, who):
        for path in (self.base / "shared").rglob(f"proposals/{who}/*.json"):
            self.hub("dana", "approve", str(path))

    def test_a_team_draft_holds_only_what_the_whole_team_can_read(self):
        text = self.hub("dana", "status-draft", *self.team, "--today", "2027-05-08")
        self.assertNotIn("Contoso", text)
        self.assertNotIn("discount", text)
        self.assertNotIn("at risk.", text, "a private promise can't show through as a problem either")
        self.assertIn("No open promises are recorded.", text)
        self.assertIn("Payments API. Planned to finish 2027-05-20.", text)
        self.assertIn("only what everyone in launch can already read", text)
        self.assertIn("discount", self.hub("dana", "status-draft", "--today", "2027-05-08"), "my own draft has it")

    def test_a_shared_promise_is_reported_in_its_approved_words(self):
        self.hub("dana", "share", "launch", *self.team, "--summary", "Contoso launch")
        self.approve("dana")
        text = self.hub("dana", "status-draft", *self.team, "--today", "2027-05-08")
        self.assertIn("Contoso launch. Commitment due 2027-05-12 may not hold", self.section(text, "At risk"))
        self.assertNotIn("discount", text)
        mine = self.hub("dana", "status-draft", "--today", "2027-05-08")
        self.assertEqual(mine.count("may not hold"), 1, "my promise and its shared copy are one item")
        self.assertNotIn("Sam's leave", text + mine)

    def test_a_team_i_have_not_joined_is_refused(self):
        self.start("sam")
        self.assertIn("hasn't joined", self.refused("sam", "status-draft", *self.team))


if __name__ == "__main__":
    unittest.main()
