"""Rung 5: the same patient may not sit on both sides of the exam.

M1 draws no folds — that is M2. It writes the split key into the contract,
tests the assertion M2 will call, and measures how much repeat structure the
cohort actually holds, because a rule that guards against nothing would be
indistinguishable from a rule that is never reached.
"""

from __future__ import annotations

import unittest

from bedline import audit
from bedline.contract import SPLIT_KEY, LeakageError, assert_no_patient_overlap
from tests.support import requires_snapshot


class TheAssertion(unittest.TestCase):
    def test_a_shared_patient_raises_and_is_named(self):
        with self.assertRaises(LeakageError) as caught:
            assert_no_patient_overlap(
                ["002-10406", "003-11111", "004-22222"], ["002-10406", "005-33333"]
            )
        message = str(caught.exception)
        self.assertIn("002-10406", message)
        self.assertIn(SPLIT_KEY, message)

    def test_the_message_counts_every_shared_patient(self):
        with self.assertRaises(LeakageError) as caught:
            assert_no_patient_overlap(["a", "b", "c"], ["a", "b"])
        self.assertIn("2 patient(s) shared", str(caught.exception))

    def test_disjoint_folds_pass(self):
        assert_no_patient_overlap(["002-10406"], ["003-11111"])

    def test_empty_folds_pass(self):
        assert_no_patient_overlap([], [])
        assert_no_patient_overlap(["002-10406"], [])

    def test_keys_are_compared_as_text(self):
        # A fold built from a dataframe column and one built from a CSV read
        # must not differ merely because one holds ints and the other strings.
        with self.assertRaises(LeakageError):
            assert_no_patient_overlap([10406], ["10406"])

    def test_splitting_by_stay_would_leak_where_splitting_by_patient_does_not(self):
        # Two stays, one patient. A stay-level split puts that person on both
        # sides; a patient-level split cannot.
        stays = [("s1", "p1"), ("s2", "p1")]
        train_stays, heldout_stays = [stays[0]], [stays[1]]
        with self.assertRaises(LeakageError):
            assert_no_patient_overlap(
                [patient for _stay, patient in train_stays],
                [patient for _stay, patient in heldout_stays],
            )


@requires_snapshot
class TheCohortReallyNeedsIt(unittest.TestCase):
    """The rule guards against something measurable, not a hypothetical."""

    @classmethod
    def setUpClass(cls):
        cls.report = audit.build_report()

    def test_the_cohort_holds_patients_with_more_than_one_stay(self):
        cohort = self.report["cohort"]
        self.assertGreater(cohort["patients_with_more_than_one_stay"], 0)
        self.assertGreater(cohort["max_stays_for_one_patient"], 1)
        self.assertLess(cohort["patients"], cohort["stays"])

    def test_the_histogram_accounts_for_every_stay_and_patient(self):
        cohort = self.report["cohort"]
        histogram = {int(k): int(v) for k, v in cohort["stays_per_patient_histogram"].items()}
        self.assertEqual(sum(histogram.values()), cohort["patients"])
        self.assertEqual(
            sum(stays * patients for stays, patients in histogram.items()), cohort["stays"]
        )

    def test_the_reported_repeat_count_matches_the_histogram(self):
        cohort = self.report["cohort"]
        histogram = {int(k): int(v) for k, v in cohort["stays_per_patient_histogram"].items()}
        repeats = sum(count for stays, count in histogram.items() if stays > 1)
        self.assertEqual(repeats, cohort["patients_with_more_than_one_stay"])
        self.assertEqual(max(histogram), cohort["max_stays_for_one_patient"])


if __name__ == "__main__":
    unittest.main()
