"""Recognizing the same initiative across different names. Suggestions only."""

import unittest

from core.entity_resolution import similarity, suggest_matches, terms

from .org import rec


class Matching(unittest.TestCase):
    def test_synonyms_and_acronyms_meet(self):
        self.assertEqual(similarity("SSO for the portal", "Portal single sign-on")[0], 1.0)
        self.assertEqual(similarity("Payroll cutover", "Migrate payroll")[0], 1.0)

    def test_unrelated_work_scores_zero(self):
        self.assertEqual(similarity("Portal SSO", "Payroll migration")[0], 0.0)

    def test_every_suggestion_explains_itself(self):
        records = [rec("i-1", "initiative", "prod-1", "Customer portal SSO"),
                   rec("i-2", "initiative", "prod-2", "Single sign-on for the client portal"),
                   rec("i-3", "initiative", "prod-2", "Payroll migration")]
        [match] = suggest_matches(records)
        self.assertEqual((match["a"], match["b"]), ("i-1", "i-2"))
        self.assertEqual(match["shared"], ["portal", "sso"])

    def test_linked_or_rejected_pairs_are_not_suggested_again(self):
        linked = [rec("i-1", "initiative", "prod-1", "Portal SSO", depends_on=["i-2"]),
                  rec("i-2", "initiative", "prod-2", "Portal single sign-on")]
        rejected = [rec("i-1", "initiative", "prod-1", "Portal SSO", data={"not_same_as": ["i-2"]}),
                    rec("i-2", "initiative", "prod-2", "Portal single sign-on")]
        self.assertEqual(suggest_matches(linked), [])
        self.assertEqual(suggest_matches(rejected), [])

    def test_different_kinds_are_never_matched(self):
        records = [rec("i-1", "initiative", "prod-1", "Portal SSO"), rec("w-1", "work_item", "eng-1", "Portal SSO")]
        self.assertEqual(suggest_matches(records), [])

    def test_matching_never_changes_the_records(self):
        records = [rec("i-1", "initiative", "prod-1", "Portal SSO"), rec("i-2", "initiative", "prod-2", "Portal single sign-on")]
        before = [dict(r) for r in records]
        suggest_matches(records)
        self.assertEqual(records, before)

    def test_terms_ignore_filler_words(self):
        self.assertEqual(terms("The new project for the portal"), {"portal"})


if __name__ == "__main__":
    unittest.main()
