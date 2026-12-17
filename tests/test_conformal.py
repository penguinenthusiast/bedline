"""Coverage, honest and not.

The subtle leak in M3 is calibrating the interval on the fold it is about to
be scored against. It does not crash, it produces no wrong-looking number, and
the coverage it reports is excellent. These tests refuse it -- and first prove
that the dishonest version would in fact have looked better, so that the
refusal is guarding something real rather than nothing at all.

That is the dead smoke alarm this portfolio found in Cohort Atlas: a control
that fires on nothing, passes forever, and tells you only that it is switched
on.
"""

from __future__ import annotations

import unittest

import numpy as np

from bedline import conformal, model
from bedline.contract import (
    CALIBRATION_SEED,
    N_FOLDS,
    CALIBRATION_SHARE,
    CONFORMAL_LEVELS,
    HEADLINE_VARIANT,
    LeakageError,
    ProtocolError,
)
from tests.support import requires_features


class TheQuantileIsTheConformalOneNotAPercentile(unittest.TestCase):
    """Runs without the snapshot: it is arithmetic over invented residuals."""

    def test_the_rank_is_the_finite_sample_corrected_one(self):
        residuals = np.arange(1.0, 101.0)
        # ceil((100 + 1) * 0.8) = 81, so the 81st smallest, which is 81.0.
        self.assertEqual(conformal.quantile_of_residuals(residuals, 0.80), 81.0)

    def test_it_never_runs_off_the_end_of_a_short_calibration_set(self):
        residuals = np.array([0.5, 1.5, 2.5])
        self.assertEqual(conformal.quantile_of_residuals(residuals, 0.99), 2.5)

    def test_a_level_outside_zero_to_one_is_refused(self):
        for level in (0.0, 1.0, 1.5, -0.2):
            with self.subTest(level=level), self.assertRaises(ProtocolError):
                conformal.quantile_of_residuals(np.array([1.0, 2.0]), level)

    def test_the_interval_comes_back_in_days_and_never_goes_negative(self):
        centre = np.log1p(np.array([0.2, 3.0]))
        low, high = conformal.interval(centre, 2.0, inverse_log=True)
        self.assertTrue((low >= 0).all())
        self.assertTrue((high > low).all())

    def test_coverage_counts_both_ends_as_inside(self):
        low = np.array([1.0, 1.0])
        high = np.array([2.0, 2.0])
        truth = np.array([1.0, 2.0])
        self.assertTrue(conformal.coverage(low, high, truth).all())


@requires_features
class TheCalibrationSetComesOutOfTheTrainingFold(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cohort = model.load()
        cls.training = cls.cohort.fold != 0
        cls.split = conformal.split_by_patient(cls.training, cls.cohort.patient)

    def test_the_two_parts_share_no_patient(self):
        fitting = set(self.cohort.patient[self.split.fitting].tolist())
        calibration = set(self.cohort.patient[self.split.calibration].tolist())
        self.assertEqual(fitting & calibration, set())

    def test_the_two_parts_together_are_the_training_fold(self):
        combined = self.split.fitting | self.split.calibration
        self.assertTrue((combined == self.training).all())

    def test_the_calibration_part_is_about_the_declared_share(self):
        fitting, calibration = self.split.sizes
        share = calibration / (fitting + calibration)
        self.assertAlmostEqual(share, CALIBRATION_SHARE, delta=0.04)

    def test_no_calibration_row_comes_from_the_test_fold(self):
        self.assertNotIn(0, set(self.cohort.fold[self.split.calibration].tolist()))

    def test_a_calibration_drawn_from_the_test_fold_is_refused(self):
        with self.assertRaises(LeakageError) as caught:
            conformal.assert_honest(
                self.cohort.fold[self.cohort.fold == 0],
                0,
                self.cohort.patient[self.split.fitting],
                self.cohort.patient[self.split.calibration],
            )
        self.assertIn("test fold", str(caught.exception))

    def test_a_calibration_sharing_a_patient_with_the_fitting_set_is_refused(self):
        with self.assertRaises(LeakageError) as caught:
            conformal.assert_honest(
                self.cohort.fold[self.split.calibration],
                0,
                self.cohort.patient[self.training],
                self.cohort.patient[self.split.calibration],
            )
        self.assertIn("fitting part", str(caught.exception))

    def test_a_share_outside_zero_to_one_is_refused(self):
        with self.assertRaises(ProtocolError):
            conformal.split_by_patient(self.training, self.cohort.patient, share=1.0)


@requires_features
class CalibratingOnTheTestFoldWouldHaveLookedBetter(unittest.TestCase):
    """The smoke alarm, with smoke held under it.

    Two intervals for every fold: one calibrated on part of the training fold,
    the other on the test fold itself. The dishonest one is measured first. If
    its coverage were not visibly better, the assertion refusing it would be
    decoration.

    What "better" means here is worth stating, because the first version of
    this test asserted the wrong thing. The cheat is not reliably narrower --
    on fold 0 it is a little wider, because the model happens to do worse there
    than on the slice it was calibrated against. What the cheat always is, is
    better calibrated to the fold it is about to be marked on, which is exactly
    the property a reader would take as evidence that it works.
    """

    @classmethod
    def setUpClass(cls):
        cohort = model.load()
        cls.cohort = cohort
        cls.level = CONFORMAL_LEVELS[0]
        cls.honest = []
        cls.cheating = []

        for fold in range(N_FOLDS):
            test = cohort.fold == fold
            training = ~test
            split = conformal.split_by_patient(
                training, cohort.patient, seed=CALIBRATION_SEED + fold
            )
            fitted = model.fit(
                HEADLINE_VARIANT,
                cohort,
                split.fitting,
                training_fold_rows=int(split.fitting.sum()),
            )
            centre = fitted.predict_transformed(cohort.x[test])

            honest_residuals = np.abs(
                np.log1p(cohort.y[split.calibration])
                - fitted.predict_transformed(cohort.x[split.calibration])
            )
            # The cheat: measure the residuals on the fold about to be scored.
            cheating_residuals = np.abs(np.log1p(cohort.y[test]) - centre)

            for residuals, into in (
                (honest_residuals, cls.honest),
                (cheating_residuals, cls.cheating),
            ):
                width = conformal.quantile_of_residuals(residuals, cls.level)
                low, high = conformal.interval(centre, width, inverse_log=True)
                into.append(float(conformal.coverage(low, high, cohort.y[test]).mean()))

    def test_the_dishonest_interval_lands_nearer_its_promise_in_every_fold(self):
        for fold in range(N_FOLDS):
            with self.subTest(fold=fold):
                self.assertLessEqual(
                    abs(self.cheating[fold] - self.level),
                    abs(self.honest[fold] - self.level),
                    "calibrating on the test fold did not land closer to the nominal "
                    "level, so the refusal in conformal.assert_honest guards nothing",
                )

    def test_and_the_gap_is_large_enough_that_someone_would_notice(self):
        honest = float(np.mean([abs(c - self.level) for c in self.honest]))
        cheating = float(np.mean([abs(c - self.level) for c in self.cheating]))
        self.assertLess(cheating, honest / 2)

    def test_the_honest_coverage_is_the_one_the_report_publishes(self):
        from bedline import evaluate

        published = next(
            row
            for row in evaluate.load_report()["intervals"]
            if row["method"] == "split_conformal" and row["promised"] == 100 * self.level
        )
        self.assertAlmostEqual(published["delivered"], 100 * float(np.mean(self.honest)), delta=1.5)


if __name__ == "__main__":
    unittest.main()
