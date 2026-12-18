"""One person can have different duties on two launches they can read."""
import unittest

from core.detect import detect
from core.views import build_view
from renderers.markdown import render_preview
from .org import REGISTRY, model, profile, rec, store

PRODUCT = ("own_customer_problems", ["objective-payroll"])
DELIVERY = ("coordinate_teams", ["objective-portal"])


def hub(*duties, pinned=(), shared_dependency=False):
    people = model()
    records = store(extra=[
        rec("commitment-b", "commitment", "account-owner-3", basis="promise", due_day=10,
            depends_on=["work-payroll"], supports=["objective-payroll"]),
    ])
    if shared_dependency:
        records["work-portal"]["depends_on"] = ["work-payroll"]
    records, _ = detect(records, 10, people)
    p = profile("prod-2", *duties, layout={"mode": "full", "pinned": list(pinned)})
    return build_view("prod-2", p, records, people, REGISTRY)


def items(view, module):
    return {i["record"] for m in view["modules"] if m["type"] == module for i in m["items"]}


class CapacityRouting(unittest.TestCase):
    def test_product_action_only_for_payroll(self):
        view = hub(PRODUCT, DELIVERY, pinned=["roadmap"])
        self.assertEqual(view["action"]["target"], "work-payroll")
        self.assertEqual(items(view, "roadmap"), {"work-payroll", "commitment-b"})

    def test_project_manager_only_coordinates_portal_even_when_owning_payroll_work(self):
        view = hub(DELIVERY, PRODUCT)
        self.assertEqual(items(view, "dependency_map"), {"commitment-a", "conflict-commitment-a"})
        self.assertEqual(items(view, "ondatrace_today"), {"metric-portal"})

    def test_shared_dependency_does_not_transfer_release_ownership(self):
        view = hub(PRODUCT, DELIVERY, shared_dependency=True)
        self.assertNotIn("commitment-a", items(view, "roadmap"))
        self.assertIn("conflict-commitment-a", items(view, "dependency_map"))

    def test_two_product_assignments_share_one_roadmap(self):
        view = hub(PRODUCT, ("own_customer_problems", ["objective-portal"]))
        self.assertTrue({"commitment-a", "commitment-b"} <= items(view, "roadmap"))

    def test_preview_shows_scope_next_to_responsibility(self):
        preview = render_preview(profile("prod-2", PRODUCT, DELIVERY), REGISTRY)
        for signal, ids in (PRODUCT, DELIVERY):
            self.assertTrue(any(signal in line and ids[0] in line for line in preview.splitlines()))
