"""Issue 04: render the first four hubs.

Acceptance: switch fictional identities. Each sees the right next step and only
permitted evidence.
"""

import json
import unittest
from pathlib import Path

from core.access import build_model, visible_records
from core.replay import replay
from core.views import build_view
from renderers.hub_markdown import render_hub

ROOT = Path(__file__).resolve().parent.parent
ACME = ROOT / "examples" / "acme"
REGISTRY = json.loads((ROOT / "modules" / "registry.json").read_text())
IDENTITIES = json.loads((ACME / "identities.json").read_text())
MODEL = build_model(IDENTITIES)
BASELINE = json.loads((ACME / "records.json").read_text())["records"]
EVENTS = json.loads((ACME / "events.json").read_text())["events"]
EXPECTED = json.loads((ACME / "expected.json").read_text())
PROFILE_FOR = {
    "eng-1": "acme-engineer", "prod-1": "acme-product-manager", "proj-1": "acme-project-manager",
    "sponsor-1": "acme-sponsor", "outsider-1": "acme-finance-analyst",
}
PROFILES = {i: json.loads((ROOT / "profiles" / f"{name}.json").read_text()) for i, name in PROFILE_FOR.items()}
LEAK_TERMS = ["acme", "plat-412", "sso", "single sign-on", "portal", "contractor"]


def store_at(phase):
    through = EXPECTED["phases"][phase]["after_event"]
    if through is None:
        return {r["id"]: r for r in BASELINE}
    return replay(BASELINE, EVENTS, MODEL, through)[0]


def view(identity, phase):
    return build_view(identity, PROFILES[identity], store_at(phase), MODEL, REGISTRY)


class MatchesTheSpecification(unittest.TestCase):
    def test_highlights_actions_and_decisions_match_expected(self):
        for phase, views in EXPECTED["views"].items():
            for identity, want in views.items():
                with self.subTest(phase=phase, identity=identity):
                    got = view(identity, phase)
                    self.assertEqual(got["highlights"], want["highlights"])
                    want_action = want["action"]
                    got_action = got["action"] and {"id": got["action"]["id"], "target": got["action"]["target"]}
                    self.assertEqual(got_action, want_action)
                    if "decisions_due" in want:
                        self.assertEqual(got["decisions_due"], want["decisions_due"])
                    if "modules" in want:
                        self.assertEqual([m["type"] for m in got["modules"]], want["modules"])
                    if "status_draft" in want:
                        draft = next(m for m in got["modules"] if m["type"] == "status_draft")
                        self.assertEqual([(i["reason"].split(". ")[0].rstrip("."), i["record"]) for i in draft["items"]],
                                         [(w["heading"], w["record"]) for w in want["status_draft"]])

    def test_four_viewers_each_get_a_different_first_action(self):
        actions = {
            "eng-1": view("eng-1", "opening")["action"]["id"],
            "prod-1": view("prod-1", "opening")["action"]["id"],
            "proj-1": view("proj-1", "opening")["action"]["id"],
            "sponsor-1": view("sponsor-1", "escalated")["action"]["id"],
        }
        self.assertEqual(len(set(actions.values())), 4)


class PermittedEvidenceOnly(unittest.TestCase):
    def test_every_reference_in_every_view_is_readable(self):
        for phase in EXPECTED["phases"]:
            store = store_at(phase)
            for identity in PROFILES:
                readable = {r["id"] for r in visible_records(identity, store, MODEL)}
                got = view(identity, phase)
                for module in got["modules"]:
                    for item in module["items"]:
                        self.assertIn(item["record"], readable)
                        for ref in item["evidence"]:
                            self.assertIn(ref, readable, f"{phase}/{identity} evidence {ref}")
                self.assertLessEqual(set(got["records"]), readable)

    def test_outsider_hub_is_empty_and_mentions_nothing(self):
        for phase in EXPECTED["phases"]:
            got = view("outsider-1", phase)
            self.assertEqual(got["records_visible"], 0)
            self.assertEqual(got["highlights"], [])
            self.assertIsNone(got["action"])
            text = (json.dumps(got) + render_hub(got, "Casey", "finance analyst")).lower()
            for term in LEAK_TERMS:
                self.assertNotIn(term, text, f"{phase}: {term}")

    def test_private_note_never_reaches_another_hub(self):
        for phase in EXPECTED["phases"]:
            for identity in ("prod-1", "proj-1", "sponsor-1"):
                text = json.dumps(view(identity, phase)).lower()
                self.assertNotIn("note-eng-1", text)
                self.assertNotIn("contractor", text)

    def test_engineers_own_hub_does_not_show_the_note_as_shared_work(self):
        got = view("eng-1", "opening")
        self.assertNotIn("note-eng-1", [h["record"] for h in got["highlights"]])


class Rendering(unittest.TestCase):
    def test_markdown_hub_shows_the_next_step_first(self):
        text = render_hub(view("proj-1", "opening"), "Dana", "project manager")
        lines = [l for l in text.splitlines() if l.strip()]
        self.assertTrue(lines[1].startswith("**Next step:**"))
        self.assertIn("draft a decision request", lines[1])

    def test_empty_modules_collapse(self):
        text = render_hub(view("eng-1", "opening"), "Riley", "software engineer")
        self.assertIn("Review inbox: nothing waiting", text)

    def test_markdown_marks_the_basis_of_each_item(self):
        text = render_hub(view("proj-1", "opening"), "Dana", "project manager")
        self.assertIn("(inference)", text)
        self.assertIn("(observed)", text)


class Demo(unittest.TestCase):
    def test_demo_page_is_current(self):
        from renderers.demo import ROOT as DEMO_ROOT, build_data
        page = (DEMO_ROOT / "demo" / "index.html").read_text()
        template = (DEMO_ROOT / "renderers" / "demo_template.html").read_text()
        fresh = template.replace("__DATA__", json.dumps(build_data(), indent=1).replace("</", "<\\/"))
        self.assertEqual(page, fresh, "run python -m renderers.demo and commit demo/index.html")


if __name__ == "__main__":
    unittest.main()
