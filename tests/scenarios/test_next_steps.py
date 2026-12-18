"""Next steps keep up with the work.

A next step asks for something that hasn't happened yet. Once a date is
confirmed, a plan proposed or a decision requested, the hub moves on.
"""

import unittest

from core.detect import detect
from core.views import build_view

from .org import REGISTRY, model, profile, rec, store

MODEL = model()
ENGINEER = profile("eng-1", ("build_in_iterations", []))
PRODUCT = profile("prod-1", ("own_customer_problems", ["objective-portal"]))
PROJECT = profile("proj-1", ("coordinate_teams", ["objective-portal"]))

CONFIRMED = rec("forecast-portal", "forecast", "eng-1", "Day 18", basis="forecast", status="confirmed",
                about=["work-portal"], updated_day=10, data={"full_delivery_day": 18})


def proposal(owner="prod-1", **fields):
    return rec("proposal-p", "proposal", owner, "Pilot sign-in first", basis="proposal",
               status=fields.pop("status", "proposed"), depends_on=["work-portal"], **fields)


def decision(status="requested", owner="sponsor-1", depends_on=("commitment-a",), **fields):
    return rec("decision-d", "decision", owner, "Pilot first, or hold everything", basis="proposal", status=status,
               depends_on=list(depends_on), data={"requested_by": "proj-1", "deadline_day": 11}, **fields)


def action(identity, hub_profile, *extra):
    records, _ = detect(store(extra=extra), 10, MODEL)
    return build_view(identity, hub_profile, records, MODEL, REGISTRY)["action"]


class Engineer(unittest.TestCase):
    def test_unconfirmed_date_still_asks_for_one(self):
        self.assertEqual(action("eng-1", ENGINEER)["id"], "confirm_earliest_feasible_date_or_request_help")

    def test_unconfirmed_date_comes_before_reviewing_a_proposal(self):
        self.assertEqual(action("eng-1", ENGINEER, proposal())["id"], "confirm_earliest_feasible_date_or_request_help")

    def test_confirmed_late_date_asks_what_can_be_delivered_in_time(self):
        got = action("eng-1", ENGINEER, CONFIRMED)
        self.assertEqual((got["id"], got["target"]), ("offer_partial_delivery_or_request_help", "forecast-portal"))

    def test_confirmed_date_and_open_proposal_asks_for_a_review(self):
        got = action("eng-1", ENGINEER, CONFIRMED, proposal())
        self.assertEqual((got["id"], got["target"]), ("review_open_proposal", "proposal-p"))

    def test_rejected_proposal_is_not_reviewed_again(self):
        self.assertEqual(action("eng-1", ENGINEER, CONFIRMED, proposal(status="rejected"))["id"],
                         "offer_partial_delivery_or_request_help")

    def test_proposal_the_engineer_cannot_read_is_never_used(self):
        got = action("eng-1", ENGINEER, CONFIRMED, proposal(audience="personal:prod-1"))
        self.assertEqual((got["id"], got["target"]), ("offer_partial_delivery_or_request_help", "forecast-portal"))

    def test_approved_scope_change_is_not_called_proposed(self):
        approved = decision("awaiting_customer_confirmation", evidence=["proposal-p"])
        approved["data"]["approved_option"] = "pilot"
        got = action("eng-1", ENGINEER, CONFIRMED, proposal(), approved)
        self.assertEqual((got["id"], got["target"]), ("acknowledge_scope_change", "proposal-p"))
        self.assertIn("approved", got["label"])
        self.assertNotIn("proposed", got["label"])


class ProductManager(unittest.TestCase):
    def test_own_open_proposal_moves_on_to_getting_a_decision(self):
        got = action("prod-1", PRODUCT, proposal())
        self.assertEqual((got["id"], got["target"]), ("follow_proposal_to_decision", "proposal-p"))

    def test_someone_elses_proposal_needs_a_review(self):
        self.assertEqual(action("prod-1", PRODUCT, proposal(owner="eng-1"))["id"], "review_open_proposal")

    def test_withdrawn_proposal_puts_the_comparison_back(self):
        self.assertEqual(action("prod-1", PRODUCT, proposal(status="withdrawn"))["id"],
                         "compare_smaller_first_release_with_delay")


class ProjectManager(unittest.TestCase):
    DRAFT = "verify_forecast_find_owner_draft_decision_request"

    def test_requested_decision_moves_on_to_following_it_up(self):
        got = action("proj-1", PROJECT, decision())
        self.assertEqual((got["id"], got["target"]), ("follow_up_on_decision_request", "decision-d"))

    def test_rejected_request_needs_a_new_one(self):
        self.assertEqual(action("proj-1", PROJECT, decision("rejected"))["id"], self.DRAFT)

    def test_request_about_another_promise_does_not_count(self):
        other = rec("commitment-z", "commitment", "account-owner-3", "Other promise", basis="promise")
        self.assertEqual(action("proj-1", PROJECT, other, decision(depends_on=["commitment-z"]))["id"], self.DRAFT)

    def test_request_the_project_manager_cannot_read_is_never_used(self):
        self.assertEqual(action("proj-1", PROJECT, decision(audience="personal:sponsor-1"))["id"], self.DRAFT)

    def test_project_manager_who_owns_the_decision_is_asked_to_make_it(self):
        got = action("proj-1", PROJECT, decision(owner="proj-1"))
        self.assertEqual((got["id"], got["target"]),
                         ("approve_within_delegated_authority_or_request_another_option", "decision-d"))


if __name__ == "__main__":
    unittest.main()
