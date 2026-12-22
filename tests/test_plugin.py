"""The plugin folder the Claude directory installs: complete, current and described honestly."""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugin"
sys.path.insert(0, str(ROOT / "scripts"))
from package_skill import plugin_files  # noqa: E402


def text(path):
    return path.read_bytes().replace(b"\r\n", b"\n")


class PluginFolder(unittest.TestCase):
    def test_generated_files_are_current(self):
        expected = plugin_files()
        on_disk = {p.relative_to(PLUGIN).as_posix() for p in PLUGIN.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
        self.assertEqual(on_disk, set(expected) | {".claude-plugin/plugin.json", ".claude-plugin/icon.png", "README.md", "PRIVACY.md"})
        for name, content in expected.items():
            self.assertEqual(text(PLUGIN / name), content, f"{name} is out of date. Run python scripts/package_skill.py")

    def test_manifest(self):
        manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "ondatrace-org-agents", "the directory treats the name as permanent")
        for key in ("version", "description", "author", "license"):
            self.assertTrue(manifest[key])

    def test_nothing_installs_or_reaches_the_network(self):
        """The README says so, so it has to stay true."""
        installs = re.compile(r"\b(npx|uvx|pipx|bunx|pip3? install|npm install|curl|wget|git clone)\b|@latest")
        network = re.compile(r"^\s*(import|from)\s+(urllib|http|socket|requests|ssl|ftplib|smtplib|subprocess|asyncio)\b", re.M)
        for path in PLUGIN.rglob("*"):
            if path.suffix in (".py", ".md", ".json"):
                body = path.read_text(encoding="utf-8")
                self.assertIsNone(installs.search(body), path)
                self.assertIsNone(network.search(body), path)
                if path.suffix == ".py":
                    self.assertNotRegex(body, r"\.unlink\(|rmtree|os\.remove|\beval\(|\bexec\(", str(path))

    def test_instructions_schedule_nothing(self):
        """The directory refused a sister plugin for lasting changes, and the README says this one makes none."""
        skill = (PLUGIN / "skills/work-hub/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Don't create scheduled tasks", skill)
        self.assertEqual(skill.lower().count("scheduled task"), 1)

    def test_every_option_in_the_instructions_exists(self):
        cli = (PLUGIN / "skills/work-hub/scripts/hub.py").read_text(encoding="utf-8")
        docs = "".join(p.read_text(encoding="utf-8") for p in (PLUGIN / "skills/work-hub").rglob("*.md"))
        for option in set(re.findall(r"(?<![\w-])--[a-z]+", docs)):
            self.assertIn(f'"{option}"', cli)

    def test_text_in_any_language_survives(self):
        cli = PLUGIN / "skills/work-hub/scripts/hub.py"
        with tempfile.TemporaryDirectory() as tmp:
            run = lambda *a, stdin=None: subprocess.run(
                [sys.executable, "-B", "-I", str(cli), "--dir", str(Path(tmp) / "hub"), *a],
                input=stdin, capture_output=True, text=True, encoding="utf-8", check=True).stdout
            run("init", "--title", "Kierowniczka")
            run("confirm")
            items = json.dumps([{"id": "lodz", "kind": "commitment", "basis": "promise",
                                 "due_date": "2027-01-08", "summary": "Łódź 🚀 plan"}], ensure_ascii=False)
            run("add", "--file", "-", stdin=items)
            source = Path(tmp) / "items.json"
            source.write_text(items.replace("lodz", "lodz-2").replace("plan", "budget"), encoding="utf-8")
            run("add", "--file", str(source))
            saved = json.loads((Path(tmp) / "hub" / "records.json").read_text(encoding="utf-8"))
            self.assertEqual([r["summary"] for r in saved], ["Łódź 🚀 plan", "Łódź 🚀 budget"])
            self.assertIn("Łódź 🚀", run("refresh"))
            self.assertIn("Łódź 🚀", (Path(tmp) / "hub" / "hub.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
