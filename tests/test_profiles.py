"""Issue 03: interview and profile editor.

Acceptance: two people with the same title get different layouts. A hybrid
role needs no code change.
"""

import copy
import json
import unittest
from pathlib import Path

from core.contracts import ContractError
from core.profile import (
    INTERVIEW_QUESTIONS,
    apply_edit,
    compose,
    interview_gaps,
    module_types,
    save_profile,
    usable_decision_rights,
    validate_profile,
)
from renderers.markdown import render_preview

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = json.loads((ROOT / "modules" / "registry.json").read_text())
EXPECTED = json.loads((ROOT / "examples" / "acme" / "expected.json").read_text())
PROFILES = {p.stem: json.loads(p.read_text()) for p in (ROOT / "profiles").glob("*.json")}
REQUIRED = REGISTRY["required_in_every_hub"]


def layout(name):
    return module_types(compose(PROFILES[name], REGISTRY))


class Examples(unittest.TestCase):
    def test_every_example_profile_validates_and_composes(self):
        for name, profile in PROFILES.items():
            with self.subTest(name):
                validate_profile(profile, REGISTRY)
                result = layout(name)
                self.assertEqual(result[-3:], REQUIRED)

    def test_acme_profiles_produce_the_layouts_the_scenario_expects(self):
        pairs = {
            "eng-1": "acme-engineer", "prod-1": "acme-product-manager", "proj-1": "acme-project-manager",
            "sponsor-1": "acme-sponsor", "outsider-1": "acme-finance-analyst",
        }
        for identity, name in pairs.items():
            with self.subTest(identity):
                self.assertEqual(layout(name), EXPECTED["views"]["opening"][identity]["modules"])


class SameTitleDifferentHub(unittest.TestCase):
    def test_two_software_engineers_get_different_layouts(self):
        a, b = PROFILES["acme-engineer"], PROFILES["engineer-on-incident-duty"]
        self.assertEqual(a["title"], b["title"])
        self.assertNotEqual(layout("acme-engineer"), layout("engineer-on-incident-duty"))

    def test_incident_duty_puts_the_incident_queue_first(self):
        hub = compose(PROFILES["engineer-on-incident-duty"], REGISTRY)
        self.assertEqual(hub[0]["type"], "intake_queue")
        self.assertEqual(hub[0]["title"], "Incidents")

    def test_title_is_ignored_by_the_composer(self):
        renamed = copy.deepcopy(PROFILES["acme-engineer"])
        renamed["title"] = "chief everything officer"
        self.assertEqual(module_types(compose(renamed, REGISTRY)), layout("acme-engineer"))


class HybridRole(unittest.TestCase):
    def test_hybrid_lead_composes_from_existing_modules(self):
        hub = layout("engineering-lead-hybrid")
        self.assertEqual(hub[:2], ["review_inbox", "agile_board"])
        self.assertIn("dependency_map", hub)
        self.assertNotIn("status_draft", hub)
        for module in hub:
            self.assertIn(module, REGISTRY["modules"])

    def test_hybrid_lead_board_carries_its_own_label(self):
        board = next(e for e in compose(PROFILES["engineering-lead-hybrid"], REGISTRY) if e["type"] == "agile_board")
        self.assertEqual(board["title"], "My tickets")

    def test_unfamiliar_role_starts_with_intake_and_follow_ups(self):
        self.assertEqual(layout("acme-finance-analyst"), ["intake_queue"] + REQUIRED)


class Inferences(unittest.TestCase):
    def setUp(self):
        self.base = copy.deepcopy(PROFILES["acme-engineer"])
        self.base["responsibilities"].append({
            "id": "rollout", "summary": "Coordinate the Friday rollout", "signal": "coordinate_teams",
            "source": "inferred", "why": "Your typical week mentions a Friday rollout",
        })

    def test_inferred_item_must_say_why(self):
        bad = copy.deepcopy(self.base)
        del bad["responsibilities"][-1]["why"]
        with self.assertRaises(ContractError):
            validate_profile(bad, REGISTRY)

    def test_unanswered_inference_shapes_nothing_and_blocks_saving(self):
        self.assertNotIn("ondatrace_today", module_types(compose(self.base, REGISTRY)))
        with self.assertRaisesRegex(ContractError, "need a yes or no"):
            save_profile(self.base, REGISTRY)

    def test_confirmed_inference_adds_modules(self):
        self.base["responsibilities"][-1]["confirmed"] = True
        self.assertIn("ondatrace_today", module_types(compose(self.base, REGISTRY)))
        save_profile(self.base, REGISTRY)

    def test_declined_inference_stays_out(self):
        self.base["responsibilities"][-1]["confirmed"] = False
        self.assertNotIn("ondatrace_today", module_types(compose(self.base, REGISTRY)))
        save_profile(self.base, REGISTRY)

    def test_preview_marks_the_suggestion_and_why(self):
        text = render_preview(self.base, REGISTRY)
        self.assertIn("suggested, needs your yes or no", text)
        self.assertIn("Friday rollout", text)


class Saving(unittest.TestCase):
    def test_unconfirmed_profile_is_not_saved(self):
        draft = copy.deepcopy(PROFILES["acme-engineer"])
        draft["confirmed"] = False
        with self.assertRaisesRegex(ContractError, "not confirmed"):
            save_profile(draft, REGISTRY)

    def test_claimed_decision_right_is_not_usable_until_authorized(self):
        lead = PROFILES["engineering-lead-hybrid"]
        self.assertEqual(usable_decision_rights(lead), [])
        self.assertIn("not used until someone authorizes it", render_preview(lead, REGISTRY))
        self.assertEqual(len(usable_decision_rights(PROFILES["acme-sponsor"])), 1)

    def test_unknown_signal_is_rejected(self):
        bad = copy.deepcopy(PROFILES["acme-engineer"])
        bad["responsibilities"][0]["signal"] = "vibes"
        with self.assertRaisesRegex(ContractError, "unknown signal"):
            validate_profile(bad, REGISTRY)

    def test_profile_has_no_place_for_a_performance_score(self):
        bad = copy.deepcopy(PROFILES["acme-engineer"])
        bad["performance_score"] = 3
        with self.assertRaises(ContractError):
            validate_profile(bad, REGISTRY)


class Edits(unittest.TestCase):
    def setUp(self):
        self.profile = PROFILES["acme-engineer"]

    def test_remove_then_regenerate_keeps_it_removed(self):
        edited = apply_edit(self.profile, "remove", "review_inbox", REGISTRY)
        self.assertNotIn("review_inbox", module_types(compose(edited, REGISTRY)))
        edited["responsibilities"].append(
            {"id": "more-reviews", "summary": "Approve design docs", "signal": "review_others_work", "source": "stated"}
        )
        self.assertNotIn("review_inbox", module_types(compose(edited, REGISTRY)))

    def test_move_sticks_after_regeneration(self):
        edited = apply_edit(self.profile, "move", "review_inbox", REGISTRY, position=0)
        self.assertEqual(module_types(compose(edited, REGISTRY))[0], "review_inbox")
        edited["outcomes"].append("Fewer rollbacks")
        self.assertEqual(module_types(compose(edited, REGISTRY))[0], "review_inbox")

    def test_keep_pins_to_the_top(self):
        edited = apply_edit(self.profile, "keep", "recurring_checklist", REGISTRY)
        self.assertEqual(module_types(compose(edited, REGISTRY))[0], "recurring_checklist")

    def test_missing_work_adds_a_module(self):
        edited = apply_edit(self.profile, "missing_work", "decision_log", REGISTRY)
        self.assertIn("decision_log", module_types(compose(edited, REGISTRY)))

    def test_required_modules_cannot_be_removed(self):
        with self.assertRaisesRegex(ContractError, "every workspace"):
            apply_edit(self.profile, "remove", "what_changed", REGISTRY)

    def test_edits_never_touch_responsibilities(self):
        edited = apply_edit(self.profile, "remove", "agile_board", REGISTRY)
        self.assertEqual(edited["responsibilities"], self.profile["responsibilities"])

    def test_unknown_module_edit_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "unknown module type"):
            apply_edit(self.profile, "missing_work", "crystal_ball", REGISTRY)


class BriefMode(unittest.TestCase):
    def test_brief_keeps_top_modules_plus_required(self):
        full = copy.deepcopy(PROFILES["acme-project-manager"])
        brief = copy.deepcopy(full)
        brief["layout"]["mode"] = "brief"
        self.assertEqual(
            module_types(compose(brief, REGISTRY)),
            module_types(compose(full, REGISTRY))[:REGISTRY["brief_mode_limit"]] + REQUIRED,
        )


class Interview(unittest.TestCase):
    def test_empty_draft_asks_all_five_questions(self):
        self.assertEqual(interview_gaps({}), list(INTERVIEW_QUESTIONS))

    def test_full_profile_asks_nothing(self):
        self.assertEqual(interview_gaps(PROFILES["acme-engineer"]), [])

    def test_only_gaps_are_asked(self):
        draft = {"outcomes": ["Ship SSO"], "responsibilities": [{"id": "x"}]}
        self.assertEqual(interview_gaps(draft), ["dependencies", "routines", "sources"])


if __name__ == "__main__":
    unittest.main()
