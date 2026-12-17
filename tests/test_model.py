"""Fitting stays inside the fold it was handed.

M2 wrote assert_fitted_inside_fold against invented numbers because M2 fits
nothing. These are the first tests that run it on a real fit, which is the
whole reason the assertion was written a milestone early.
"""

from __future__ import annotations

import unittest

import numpy as np

from bedline import model
from bedline.contract import (
    HEADLINE_VARIANT,
    N_FOLDS,
    VARIANTS,
    FeatureError,
    LeakageError,
    model_feature_count,
)
from tests.support import requires_features


@requires_features
class TheCohortIsTheOneTheContractDescribes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cohort = model.load()

    def test_one_row_per_stay_and_no_label_among_the_columns(self):
        self.assertEqual(len(set(self.cohort.stay_ids.tolist())), len(self.cohort))
        self.assertNotIn("remaining_stay_days", self.cohort.columns)
        self.assertNotIn("label", self.cohort.columns)

    def test_the_model_is_handed_every_column_the_contract_names(self):
        self.assertEqual(len(self.cohort.columns), model_feature_count())

    def test_blanks_arrive_as_blanks_rather_than_as_a_category(self):
        """A blank admission source must not become a code of its own.

        It did, in the first version of this module: OrdinalEncoder mapped the
        missing value to -1, which a tree splits on as happily as any other
        number. The count below is the same one reports/feature-audit.json
        states, and it is here so the two can never drift apart.
        """
        from bedline import coverage

        blanks = int(np.isnan(self.cohort.x).any(axis=0).sum())
        self.assertEqual(blanks, coverage.load_report()["missingness"]["columns_with_blanks"])

    def test_the_categorical_vocabularies_use_no_label(self):
        """The codes are positions in sorted order: a relabelling, not a fit."""
        for name, vocabulary in self.cohort.vocabularies.items():
            self.assertEqual(list(vocabulary), sorted(vocabulary), name)
            self.assertNotIn("", vocabulary, name)


@requires_features
class AFitSeesTheTrainingFoldAndNothingMore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cohort = model.load()
        cls.training = cls.cohort.fold != 0

    def test_every_declared_variant_fits_on_the_training_fold(self):
        rows = int(self.training.sum())
        for variant in VARIANTS:
            with self.subTest(variant=variant):
                fitted = model.fit(variant, self.cohort, self.training, training_fold_rows=rows)
                predicted = fitted.predict(self.cohort.x[self.cohort.fold == 0])
                self.assertEqual(len(predicted), int((self.cohort.fold == 0).sum()))
                self.assertTrue(np.isfinite(predicted).all(), variant)

    def test_a_fit_handed_the_whole_cohort_is_refused(self):
        everything = np.ones(len(self.cohort), dtype=bool)
        with self.assertRaises(LeakageError) as caught:
            model.fit(
                HEADLINE_VARIANT,
                self.cohort,
                everything,
                training_fold_rows=int(self.training.sum()),
            )
        self.assertIn("1595", str(caught.exception).replace(",", ""))

    def test_the_whole_cohort_would_have_scored_better(self):
        """The dead smoke alarm check: prove the cheat would have looked good.

        An assertion that refuses something harmless is an assertion nobody
        can tell is working. Before trusting the refusal above, fit the model
        on all 1,595 rows and score it on fold 0 -- the rows it has just been
        shown. If that did not beat the honest fit, the refusal would be
        guarding nothing.
        """
        test = self.cohort.fold == 0
        honest = model.fit(
            HEADLINE_VARIANT,
            self.cohort,
            self.training,
            training_fold_rows=int(self.training.sum()),
        )
        everything = np.ones(len(self.cohort), dtype=bool)
        cheating = model.fit(HEADLINE_VARIANT, self.cohort, everything)

        truth = self.cohort.y[test]
        honest_mae = float(np.mean(np.abs(truth - honest.predict(self.cohort.x[test]))))
        cheating_mae = float(np.mean(np.abs(truth - cheating.predict(self.cohort.x[test]))))
        self.assertLess(
            cheating_mae,
            honest_mae,
            "fitting on the whole cohort did not flatter the score, so the "
            "assertion that refuses it is not protecting anything",
        )

    def test_a_variant_the_contract_does_not_name_is_refused(self):
        with self.assertRaises(FeatureError):
            model.fit("gradient_boosting_poisson", self.cohort, self.training)

    def test_a_fit_on_fewer_columns_is_still_a_fit_on_the_fold(self):
        """The ablation refits on a subset; the fold assertion still applies."""
        keep = np.arange(len(self.cohort.columns) - 5)
        rows = int(self.training.sum())
        fitted = model.fit(
            HEADLINE_VARIANT, self.cohort, self.training, training_fold_rows=rows, columns=keep
        )
        predicted = fitted.predict(self.cohort.x[np.ix_(self.cohort.fold == 0, keep)])
        self.assertTrue(np.isfinite(predicted).all())


@requires_features
class TheFoldsAreTheOnesM2Committed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cohort = model.load()

    def test_there_are_five_and_every_stay_is_in_exactly_one(self):
        counts = np.bincount(self.cohort.fold, minlength=N_FOLDS)
        self.assertEqual(len(counts), N_FOLDS)
        self.assertEqual(int(counts.sum()), len(self.cohort))

    def test_no_patient_straddles_two_folds(self):
        for fold in range(N_FOLDS):
            here = set(self.cohort.patient[self.cohort.fold == fold].tolist())
            elsewhere = set(self.cohort.patient[self.cohort.fold != fold].tolist())
            self.assertEqual(here & elsewhere, set(), f"fold {fold}")


if __name__ == "__main__":
    unittest.main()
