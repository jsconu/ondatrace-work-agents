"""The downloadable skill connects people through approved team memory.

Review finding P0: 100 people using the skill alone got 100 islands. This test
drives the packaged skill for three people with separate private folders and
one shared group folder, and checks that an engineer's approved summary changes
the project manager's hub, while private notes and non-members stay out.
"""

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from package_skill import build  # noqa: E402


def profile(identity, title, signal, scope=()):
    return {
        "id": "my-profile", "identity": identity, "title": title, "confirmed": False,
        "responsibilities": [{"id": "main", "summary": title, "signal": signal, "source": "stated", "scope": list(scope)}],
        "outcomes": ["Ship the launch"], "sharing": {"private_topics": ["notes"]}, "layout": {"mode": "full"},
    }


def proposal_path(output):
    return next(l for l in output.splitlines() if l.startswith("Proposal saved for the publisher: ")).split(": ", 1)[1]


class TeamThroughTheSkill(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        with zipfile.ZipFile(build(base / "work-hub.skill")) as zf:
            zf.extractall(base / "installed")
        self.cli = base / "installed" / "work-hub" / "scripts" / "hub.py"
        self.team = base / "shared"
        self.homes = {who: base / who for who in ("proj-1", "eng-1", "outsider-1")}

    def tearDown(self):
        self.tmp.cleanup()

    def hub(self, who, *args, stdin=None, ok=True):
        result = subprocess.run([sys.executable, "-I", str(self.cli), "--dir", str(self.homes[who]), *args],
                                input=stdin, capture_output=True, text=True)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def start(self, who, title, signal, scope=()):
        self.hub(who, "init", "--identity", who, "--title", title)
        self.hub(who, "profile", "--file", "-", stdin=json.dumps(profile(who, title, signal, scope)))
        self.hub(who, "confirm")

    def test_approved_summary_changes_a_teammates_hub(self):
        team = ["--team", str(self.team), "--group", "launch"]
        self.start("proj-1", "project manager", "coordinate_teams", ["objective-launch"])
        self.start("eng-1", "software engineer", "build_in_iterations")
        self.start("outsider-1", "finance analyst", "run_operations")

        # The publisher sets up the group folder, and members join it
        self.hub("proj-1", "team-init", *team, "--members", "proj-1,eng-1", "--publisher", "proj-1")
        self.hub("proj-1", "join", *team)
        self.hub("eng-1", "join", *team)
        refused = self.hub("outsider-1", "join", *team, ok=False)
        self.assertIn("isn't a member", refused.stderr)

        # The project manager's own promise depends on the engineer's shared work
        self.hub("proj-1", "add", "--file", "-", stdin=json.dumps([{
            "id": "launch-promise", "kind": "commitment", "basis": "promise", "status": "active",
            "summary": "Customer launch", "due_date": "2027-02-10",
            "depends_on": ["eng-1-work-api"], "supports": ["objective-launch"]}]))

        # The engineer has a work item and a private note
        self.hub("eng-1", "add", "--file", "-", stdin=json.dumps([
            {"id": "work-api", "kind": "work_item", "summary": "Public API", "status": "in_sprint",
             "data": {"sprint_end_date": "2027-02-20"}},
            {"id": "note-1", "kind": "note", "summary": "Private worry about the vendor contract", "basis": "inference"}]))

        before = self.hub("proj-1", "refresh").stdout
        self.assertNotIn("Public API", before)

        # A preview shows the same words and writes nothing
        files = sorted(self.team.rglob("*"))
        looked = self.hub("eng-1", "share", "work-api", *team, "--summary", "Public API, sprint ends Feb 20",
                          "--field", "sprint_end_date", "--preview").stdout
        self.assertIn("sprint_end_date=2027-02-20", looked)
        self.assertIn("Nothing was written", looked)
        self.assertEqual(sorted(self.team.rglob("*")), files)

        shared = self.hub("eng-1", "share", "work-api", *team, "--summary", "Public API, sprint ends Feb 20",
                          "--field", "sprint_end_date").stdout
        self.assertIn("only after a publisher for this group approves it", shared)
        self.assertIn("sprint_end_date=2027-02-20", shared)
        self.assertNotIn("Public API", self.hub("proj-1", "refresh").stdout, "not before approval")

        pending = self.hub("proj-1", "pending", *team).stdout.strip()
        self.assertTrue(pending.endswith("work-api.json"))
        self.assertNotEqual(self.hub("eng-1", "pending", *team, ok=False).returncode, 0, "only the publisher lists them")
        self.assertNotEqual(self.hub("eng-1", "approve", pending, ok=False).returncode, 0, "only the publisher approves")
        self.hub("proj-1", "approve", pending)
        self.assertIn("Already approved", self.hub("proj-1", "approve", pending).stdout)

        after = self.hub("proj-1", "refresh").stdout
        self.assertIn("**Next step:** Verify the forecast", after)
        self.assertIn("Commitment due 2027-02-10 may not hold", after)
        self.assertIn("2027-02-20", after)
        self.assertIn("depends on work by eng-1, who can't see your promise", after)

        engineer = self.hub("eng-1", "refresh").stdout
        self.assertEqual(engineer.count("Public API, sprint ends Feb 20"), 0, "the shared copy of my own record isn't listed again")

        everything_shared = "\n".join(p.read_text() for p in self.team.rglob("*.json")).lower()
        self.assertNotIn("vendor contract", everything_shared)
        self.assertNotIn("customer launch", everything_shared, "the project manager's promise stayed personal")

        # Once the promise is shared too, the engineer whose work blocks it is told
        out = self.hub("proj-1", "share", "launch-promise", *team, "--summary", "Customer launch on Feb 10").stdout
        self.hub("proj-1", "approve", proposal_path(out))
        engineer = self.hub("eng-1", "refresh").stdout
        self.assertIn("**Next step:** Confirm the earliest feasible date", engineer)
        self.assertIn("Planned to finish 2027-02-20. A commitment due 2027-02-10 depends on it.", engineer)

        outsider = self.hub("outsider-1", "refresh").stdout
        self.assertNotIn("Public API", outsider)
        self.assertNotIn("launch", outsider.lower())


    def test_updating_a_shared_record_applies_on_top_of_the_current_version(self):
        team = ["--team", str(self.team), "--group", "launch"]
        self.start("proj-1", "project manager", "coordinate_teams")
        self.start("eng-1", "software engineer", "build_in_iterations")
        self.hub("proj-1", "team-init", *team, "--members", "proj-1,eng-1", "--publisher", "proj-1")
        self.hub("eng-1", "join", *team)
        self.hub("eng-1", "add", "--file", "-", stdin='[{"id": "work-api", "kind": "work_item", "summary": "API"}]')
        for summary in ("API, first look", "API, second look"):
            out = self.hub("eng-1", "share", "work-api", *team, "--summary", summary).stdout
            self.hub("proj-1", "approve", proposal_path(out))
        index = json.loads((self.team / "launch" / "index.json").read_text())
        self.assertEqual(index["records"]["eng-1-work-api"]["version"], 2)
        self.assertEqual(index["conflicts"], [])


if __name__ == "__main__":
    unittest.main()
