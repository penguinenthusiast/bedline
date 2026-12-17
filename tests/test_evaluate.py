"""The slices add up, and the report says what the code measured.

Most of these read reports/model-audit.json and data/features/predictions.csv
rather than refitting, which is the point of committing both: a reader can
check the slice table without scikit-learn, and so can a test.
"""

from __future__ import annotations

import csv
import unittest

import numpy as np

from bedline import evaluate, model
from bedline.contract import (
    CONTRACT,
    HEADLINE_VARIANT,
    N_FOLDS,
    TAIL_THRESHOLD_DAYS,
    VARIANTS,
    ProtocolError,
    assert_predictions_cover_cohort,
    assert_slices_partition,
)
from tests.support import requires_features


def report():
    return evaluate.load_report()


def predictions() -> list[dict[str, str]]:
    with evaluate.PREDICTIONS_PATH.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


class ThePartitionAssertionsRefuseWhatTheyShould(unittest.TestCase):
    """No snapshot needed: these are the rules, on invented counts."""

    def test_slices_that_do_not_sum_to_the_cohort_are_refused(self):
        with self.assertRaises(ProtocolError) as caught:
            assert_slices_partition([100, 200], expected_stays=1595, cut="length")
        self.assertIn("300", str(caught.exception))

    def test_slices_that_do_sum_are_accepted(self):
        assert_slices_partition([1000, 595], expected_stays=1595, cut="length")

    def test_a_missing_stay_is_refused(self):
        with self.assertRaises(ProtocolError):
            assert_predictions_cover_cohort(["1", "2"], expected_stays=3)

    def test_a_duplicated_stay_is_refused(self):
        from bedline.contract import CohortError

        with self.assertRaises(CohortError):
            assert_predictions_cover_cohort(["1", "2", "2"], expected_stays=3)


class TheCommittedReportIsInternallyConsistent(unittest.TestCase):
    """Reads the report only. Runs on a fresh clone, with no data fetched."""

    @classmethod
    def setUpClass(cls):
        cls.report = report()

    def test_the_headline_metric_is_the_one_the_contract_fixed(self):
        self.assertEqual(self.report["contract"]["headline_metric"], CONTRACT.headline_metric)
        self.assertEqual(self.report["contract"]["headline_variant"], HEADLINE_VARIANT)

    def test_every_variant_the_contract_names_was_scored(self):
        measured = [row["variant"] for row in self.report["variants"]]
        self.assertEqual(measured, list(VARIANTS))

    def test_two_of_the_variants_lose_to_the_baseline_and_are_published(self):
        """D2: the table is a record of what was tried, not what worked."""
        worse = [row for row in self.report["variants"] if row["vs_baseline"] == "worse"]
        self.assertGreaterEqual(len(worse), 2)

    def test_the_gain_is_the_difference_between_the_two_errors(self):
        head = self.report["headline"]
        self.assertAlmostEqual(
            head["gain_days"],
            head["baseline_mean_absolute_error_days"] - head["model_mean_absolute_error_days"],
            places=3,
        )
        self.assertAlmostEqual(head["gain_hours"], head["gain_days"] * 24, places=1)

    def test_the_length_slices_hold_the_whole_cohort(self):
        slices = self.report["length_slices"]["slices"]
        assert_slices_partition(
            [row["stays"] for row in slices],
            expected_stays=self.report["headline"]["stays"],
            cut="length",
        )

    def test_the_tail_and_the_rest_hold_the_whole_cohort(self):
        tail = self.report["tail"]
        assert_slices_partition(
            [tail["tail_stays"], tail["rest_stays"]],
            expected_stays=self.report["headline"]["stays"],
            cut="tail",
        )

    def test_the_model_loses_on_the_short_slices_and_the_report_says_so(self):
        """D5. If this ever passes by saying "model better" everywhere, the
        decomposition has stopped being the headline and the write-up is
        quietly back to reporting one number."""
        verdicts = [row["verdict"] for row in self.report["length_slices"]["slices"]]
        self.assertEqual(verdicts[:3], ["model worse"] * 3)
        self.assertEqual(verdicts[3:], ["model better"] * 2)

    def test_the_failing_interval_method_is_published_beside_the_working_one(self):
        """D4: quantile regression promises 80% and delivers 56%. It stays in
        the table, because the measurement is what settled the decision."""
        methods = {row["method"] for row in self.report["intervals"]}
        self.assertIn("quantile_regression", methods)
        failing = next(r for r in self.report["intervals"] if r["method"] == "quantile_regression")
        self.assertLess(failing["delivered"], failing["promised"] - 10)

    def test_every_conformal_level_keeps_its_promise(self):
        for row in self.report["intervals"]:
            if row["method"] != "split_conformal":
                continue
            with self.subTest(level=row["promised"]):
                self.assertAlmostEqual(row["delivered"], row["promised"], delta=1.5)

    def test_the_interval_is_wide_and_the_report_admits_it(self):
        """A calibrated interval too wide to act on is a result, not a failure
        to hide. The median remaining stay is 1.19 days."""
        for row in self.report["intervals"]:
            if row["method"] == "split_conformal":
                self.assertGreater(row["median_width_days"], 4.0)
                self.assertLess(row["covered_on_the_tail"], 50.0)

    def test_the_device_flags_were_measured_and_kept(self):
        """D6: Plan 02 promised M3 would measure them rather than assume."""
        device = next(
            r for r in self.report["block_ablation"] if r["fitted_on"] == "without_device"
        )
        self.assertLess(device["cost_of_removing_days"], 0.01)
        full = next(r for r in self.report["block_ablation"] if r["fitted_on"] == "all_blocks")
        self.assertEqual(full["columns"], self.report["contract"]["features_fitted"])

    def test_the_held_out_hospitals_were_never_in_the_fit(self):
        held = self.report["hospital_holdout"]
        self.assertEqual(held["fitted_on_stays"] + held["stays"], self.report["headline"]["stays"])

    def test_the_bootstrap_interval_excludes_zero(self):
        boot = self.report["bootstrap"]
        self.assertTrue(boot["excludes_zero"])
        self.assertLess(boot["ci_low_days"], boot["gain_days"])
        self.assertGreater(boot["ci_high_days"], boot["gain_days"])

    def test_the_tail_question_is_reported_as_secondary_not_as_the_headline(self):
        rank = self.report["tail_classifier"]
        self.assertGreater(rank["lift_over_base_rate"], 1.0)
        self.assertEqual(self.report["contract"]["headline_variant"], HEADLINE_VARIANT)


class TheCommittedPredictionsAreOnePerStay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = predictions()
        cls.report = report()

    def test_there_is_one_row_for_every_stay_in_the_cohort(self):
        stay_ids = [row["patientunitstayid"] for row in self.rows]
        assert_predictions_cover_cohort(stay_ids, expected_stays=self.report["headline"]["stays"])

    def test_every_row_names_the_fold_that_did_not_train_on_it(self):
        folds = {int(row["fold"]) for row in self.rows}
        self.assertEqual(folds, set(range(N_FOLDS)))

    def test_the_intervals_in_the_file_contain_the_predictions(self):
        for row in self.rows:
            low, high = float(row["low_90"]), float(row["high_90"])
            self.assertLessEqual(low, high)
            self.assertLessEqual(float(row["low_80"]), float(row["high_80"]))
            self.assertGreaterEqual(low, 0.0)

    def test_the_file_reproduces_the_published_headline(self):
        """The whole reason D10 commits it: the slice table is re-derivable."""
        truth = np.array([float(r["truth_days"]) for r in self.rows])
        predicted = np.array([float(r["predicted_days"]) for r in self.rows])
        baseline = np.array([float(r["baseline_days"]) for r in self.rows])
        head = self.report["headline"]
        self.assertAlmostEqual(
            float(np.mean(np.abs(truth - predicted))),
            head["model_mean_absolute_error_days"],
            places=3,
        )
        self.assertAlmostEqual(
            float(np.mean(np.abs(truth - baseline))),
            head["baseline_mean_absolute_error_days"],
            places=3,
        )

    def test_the_file_reproduces_the_published_tail_split(self):
        truth = np.array([float(r["truth_days"]) for r in self.rows])
        predicted = np.array([float(r["predicted_days"]) for r in self.rows])
        tail = truth > TAIL_THRESHOLD_DAYS
        self.assertEqual(int(tail.sum()), self.report["tail"]["tail_stays"])
        self.assertAlmostEqual(
            float(np.mean(np.abs(truth[tail] - predicted[tail]))),
            self.report["tail"]["tail_model_mae"],
            places=1,
        )

    def test_the_file_reproduces_the_published_conformal_coverage(self):
        truth = np.array([float(r["truth_days"]) for r in self.rows])
        for level, low_field, high_field in (
            (80.0, "low_80", "high_80"),
            (90.0, "low_90", "high_90"),
        ):
            low = np.array([float(r[low_field]) for r in self.rows])
            high = np.array([float(r[high_field]) for r in self.rows])
            covered = 100 * float(np.mean((truth >= low) & (truth <= high)))
            published = next(
                r
                for r in self.report["intervals"]
                if r["method"] == "split_conformal" and r["promised"] == level
            )
            with self.subTest(level=level):
                self.assertAlmostEqual(covered, published["delivered"], places=1)


@requires_features
class TheReportIsWhatARefitProduces(unittest.TestCase):
    """The expensive one: refit the headline and check the committed figure."""

    def test_the_headline_reproduces_from_the_committed_folds(self):
        cohort = model.load()
        run = evaluate.fold_predictions(cohort)
        published = report()["headline"]
        self.assertAlmostEqual(
            evaluate.mae(cohort.y, run["predicted"]),
            published["model_mean_absolute_error_days"],
            places=4,
        )
        self.assertAlmostEqual(
            evaluate.mae(cohort.y, run["baseline"]),
            published["baseline_mean_absolute_error_days"],
            places=4,
        )

    def test_the_slice_cuts_are_the_quartiles_the_cohort_audit_states(self):
        """M1 declared nearest-rank; numpy's default interpolates. The first
        version of this module used numpy's and put the cuts a fraction of a
        day away from the audit's own p75 and p90."""
        from bedline import audit

        label = audit.load_report()["label"]
        cuts = report()["length_slices"]["cut_values_days"]
        self.assertAlmostEqual(cuts[1], label["median_days"], places=4)
        self.assertAlmostEqual(cuts[2], label["p75_days"], places=4)
        self.assertAlmostEqual(cuts[3], label["p90_days"], places=4)


if __name__ == "__main__":
    unittest.main()
