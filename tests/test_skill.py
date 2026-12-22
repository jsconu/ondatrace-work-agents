"""Issue 06: package the single-user skill.

Acceptance: a fresh user can build, revise and refresh a hub from a pasted work
sample. This test builds the package, unzips it somewhere empty and drives the
packaged command line only, so it proves the download works on its own.
"""

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOLO = ROOT / "examples" / "solo"
sys.path.insert(0, str(ROOT / "scripts"))
from package_skill import build  # noqa: E402


class PackagedSkill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        package = build(base / "work-hub.skill")
        with zipfile.ZipFile(package) as zf:
            cls.names = zf.namelist()
            zf.extractall(base / "installed")
        cls.cli = base / "installed" / "work-hub" / "scripts" / "hub.py"
        cls.home = base / "user"
        cls.home.mkdir()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def hub(self, *args, stdin=None, ok=True):
        result = subprocess.run(
            [sys.executable, "-I", str(self.cli), "--dir", str(self.home / "hub"), *args],
            input=stdin, capture_output=True, text=True, cwd=self.home,
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_package_layout(self):
        self.assertIn("work-hub/SKILL.md", self.names)
        self.assertIn("work-hub/scripts/hub.py", self.names)
        self.assertIn("work-hub/lib/schemas/record.schema.json", self.names)
        self.assertIn("work-hub/LICENSE", self.names)
        self.assertIn("work-hub/resources/storage.md", self.names)
        self.assertIn("work-hub/resources/team-setup.md", self.names)
        self.assertIn("work-hub/resources/learning.md", self.names)
        self.assertIn("work-hub/FEEDBACK.md", self.names)
        self.assertFalse([n for n in self.names if "examples/" in n or "tests/" in n or "demo" in n])

    def test_skill_frontmatter(self):
        with zipfile.ZipFile(build(Path(self.tmp.name) / "again.skill")) as zf:
            text = zf.read("work-hub/SKILL.md").decode()
        self.assertTrue(text.startswith("---\nname: work-hub\ndescription: "))

    def test_saved_rules_survive_every_command(self):
        """rules.md is written by the assistant, so the script must leave it alone."""
        folder = self.home / "ruled"
        run = lambda *a, stdin=None: subprocess.run(
            [sys.executable, "-I", str(self.cli), "--dir", str(folder), *a],
            input=stdin, capture_output=True, text=True, cwd=self.home, check=True).stdout
        run("init", "--title", "analyst")
        rules = "# Working rules\n\n## W-1\n- Rule: Keep briefs under ten lines.\n- Status: active\n"
        (folder / "rules.md").write_text(rules)
        run("confirm")
        run("add", "--file", "-", stdin='[{"id": "recap", "kind": "followup", "summary": "Send the recap"}]')
        output = run("done", "recap") + run("refresh") + run("refresh", "--brief")
        self.assertEqual((folder / "rules.md").read_text(), rules)
        self.assertNotIn("rules.md", output)

    def test_changing_one_detail_the_documented_way_keeps_the_rest(self):
        folder = self.home / "corrected"
        run = lambda *a, stdin=None, ok=True: subprocess.run(
            [sys.executable, "-I", str(self.cli), "--dir", str(folder), *a],
            input=stdin, capture_output=True, text=True, cwd=self.home, check=ok)
        run("init", "--title", "analyst")
        run("add", "--file", "-", "--today", "2027-01-04", stdin=json.dumps([{
            "id": "vendor", "kind": "followup", "summary": "Vendor date", "due_date": "2027-01-08",
            "data": {"waiting_on": "Fabrikam"}}]))
        run("done", "vendor", "--today", "2027-01-05")
        before = json.loads((folder / "records.json").read_text())[0]
        said = run("change", "--file", "-", "--today", "2027-01-05", stdin='[{"id": "vendor", "due_date": "2027-01-15"}]').stdout
        self.assertIn("Due date moved from 2027-01-08 to 2027-01-15.", said)
        self.assertIn("history.json", said, "the changed files include the history, so it's uploaded too")
        after = json.loads((folder / "records.json").read_text())[0]
        self.assertEqual(after["due_date"], "2027-01-15")
        for key in ("status", "data", "summary", "kind", "owner"):
            self.assertEqual(after[key], before[key])
        self.assertEqual(len(run("history", "vendor").stdout.strip().splitlines()), 3)
        refused = run("add", "--file", "-", stdin='[{"id": "vendor", "kind": "followup", "summary": "Again"}]', ok=False)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("already exists", refused.stderr)

    def test_fresh_user_builds_revises_and_refreshes(self):
        # Build
        self.hub("init", "--title", "customer success manager")
        self.assertIn("What outcomes do you own", self.hub("gaps").stdout)
        self.hub("profile", "--file", "-", stdin=(SOLO / "profile.json").read_text())
        preview = self.hub("preview").stdout
        self.assertIn("needs your yes or no", preview)
        self.assertIn("Escalations", preview)

        blocked = self.hub("confirm", ok=False)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("need a yes or no", blocked.stderr)

        profile = json.loads((SOLO / "profile.json").read_text())
        profile["responsibilities"][2]["confirmed"] = True
        self.hub("profile", "--file", "-", stdin=json.dumps(profile))

        # Revise before confirming
        self.hub("edit", "remove", "kpi_exceptions")
        self.hub("edit", "move", "my_next_actions", "--position", "0")
        self.hub("confirm")

        refused = self.hub("add", "--file", "-", stdin='[{"id": "x", "kind": "note", "summary": "s", "owner": "priya"}]', ok=False)
        self.assertIn("every record is yours", refused.stderr)

        self.hub("add", "--file", str(SOLO / "records-day1.json"), "--today", "2027-01-04")
        first = self.hub("refresh", "--today", "2027-01-04").stdout
        lines = first.splitlines()
        self.assertIn("Send Fabrikam the call recap", first)
        self.assertIn("Waiting on Priya in finance.", first)
        self.assertIn("Contoso escalation", first)
        self.assertIn("Send the renewal forecast to my manager", first)
        self.assertNotIn("KPI exceptions", first)
        first_module = next(l for l in lines if l.startswith("## "))
        self.assertEqual(first_module, "## My next actions")

        # Refresh after new work arrives and something is finished
        self.hub("add", "--file", str(SOLO / "records-day2.json"), "--today", "2027-01-05")
        self.hub("done", "contoso-billing", "--today", "2027-01-05")
        self.hub("done", "contoso-billing", "--today", "2027-01-06")
        records = {r["id"]: r for r in json.loads((self.home / "hub" / "records.json").read_text())}
        self.assertEqual(records["contoso-billing"]["version"], 2, "marking done twice changes nothing")
        self.assertEqual(records["contoso-billing"]["updated_date"], "2027-01-05")
        second = self.hub("refresh", "--today", "2027-01-05").stdout
        self.assertIn("Tailspin is unhappy", second)
        what_changed = second.split("## What changed?")[1].split("## ")[0]
        self.assertIn("Tailspin", what_changed)
        self.assertNotIn("Fabrikam", what_changed)
        escalations = second.split("## Escalations")[1].split("## ")[0]
        self.assertNotIn("Contoso", escalations)
        self.assertEqual(second.splitlines()[0], "# Your workspace (customer success manager)")
        self.assertTrue((self.home / "hub" / "hub.md").exists())

        # It reports exactly which files changed, so they can be saved back to SharePoint or Drive
        report = self.hub("refresh", "--today", "2027-01-06").stdout
        changed = json.loads(next(l for l in report.splitlines() if l.startswith("CHANGED_FILES_JSON: ")).split(": ", 1)[1])
        self.assertEqual(sorted(Path(p).name for p in changed), ["hub.md", "state.json"])
        quiet = self.hub("preview").stdout
        self.assertNotIn("CHANGED_FILES_JSON", quiet, "reading changes nothing")

        # The brief is short and points to the full workspace
        brief = self.hub("refresh", "--today", "2027-01-07", "--brief").stdout
        self.assertIn("**Next step:**", brief)
        self.assertIn("Your full workspace is in hub.md.", brief)
        self.assertNotIn("## Nothing new", brief)

        # A sync conflict copy is reported, never read
        (self.home / "hub" / "records-DESKTOP-4F2K.json").write_text("[]")
        flagged = self.hub("refresh", "--today", "2027-01-08").stdout
        self.assertIn("records-DESKTOP-4F2K.json", flagged)
        self.assertIn("looks like a sync conflict copy", flagged)
        (self.home / "hub" / "records-DESKTOP-4F2K.json").unlink()

        # The manual edits survived every refresh
        saved = json.loads((self.home / "hub" / "profile.json").read_text())
        self.assertIn("kpi_exceptions", saved["layout"]["removed"])

        # A profile change keeps the layout edits
        saved["outcomes"].append("Fewer escalations")
        self.hub("profile", "--file", "-", stdin=json.dumps(saved))
        again = json.loads((self.home / "hub" / "profile.json").read_text())
        self.assertIn("kpi_exceptions", again["layout"]["removed"])
        self.assertFalse(again["confirmed"], "a changed profile needs confirming again")

    def test_refresh_needs_a_confirmed_profile(self):
        folder = self.home / "other"
        run = lambda *a, **k: subprocess.run([sys.executable, "-I", str(self.cli), "--dir", str(folder), *a],
                                              capture_output=True, text=True, **k)
        self.assertEqual(run("init", "--title", "analyst").returncode, 0)
        result = run("refresh")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("confirm the profile", result.stderr)


if __name__ == "__main__":
    unittest.main()
