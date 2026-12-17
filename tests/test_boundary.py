"""Rungs 1 to 4 and 6 of the boundary ladder must refuse bad input.

Rung 5, the patient split, has its own file: tests/test_splits.py.

Most tests check that correct input gives the right answer. These check the
opposite: that wrong input is refused, and that the message names the stay and
the field. A validator that accepts everything would pass a "real data loads"
test too.
"""

from __future__ import annotations

import unittest

from bedline.contract import (
    PREDICTION_MINUTE,
    BoundaryError,
    CohortError,
    ProtocolError,
    assert_feature_sources,
    assert_headline_metric,
    assert_measurement_in_window,
    in_window,
    is_eligible_duration,
    parse_age,
    remaining_stay_days,
)


class Rung1MeasurementAfterThePredictionTime(unittest.TestCase):
    def test_a_lab_from_after_the_window_is_refused(self):
        with self.assertRaises(BoundaryError) as caught:
            assert_measurement_in_window(2180, feature="mean_lactate", stay_id=141168)
        message = str(caught.exception)
        self.assertIn("mean_lactate", message)
        self.assertIn("141168", message)
        self.assertIn("2180", message)
        self.assertIn("1440", message)

    def test_a_lab_inside_the_window_is_accepted(self):
        self.assertEqual(
            assert_measurement_in_window(180, feature="mean_lactate", stay_id=141168), 180
        )

    def test_the_window_is_closed_at_both_ends(self):
        self.assertTrue(in_window(0))
        self.assertTrue(in_window(1440))
        self.assertFalse(in_window(1441))
        self.assertFalse(in_window(-1))


class Rung2MeasurementBeforeTimeZero(unittest.TestCase):
    def test_a_negative_offset_is_refused(self):
        with self.assertRaises(BoundaryError) as caught:
            assert_measurement_in_window(-45, feature="first_sodium", stay_id=141168)
        message = str(caught.exception)
        self.assertIn("-45", message)
        self.assertIn("[0, 1440]", message)

    def test_a_blank_offset_does_not_become_zero(self):
        # Coercing a blank to 0 would place an unrecorded measurement exactly
        # at time zero, which is inside the window.
        self.assertFalse(in_window(""))
        self.assertFalse(in_window(None))
        with self.assertRaises(BoundaryError):
            assert_measurement_in_window("", feature="first_sodium", stay_id=141168)


class Rung3FieldFinalisedAtDischarge(unittest.TestCase):
    def test_an_apache_result_column_is_refused_as_a_feature(self):
        with self.assertRaises(BoundaryError) as caught:
            assert_feature_sources(["age", "actualiculos"])
        self.assertIn("actualiculos", str(caught.exception))
        self.assertIn("discharge", str(caught.exception))

    def test_the_whole_apache_table_is_refused(self):
        with self.assertRaises(BoundaryError):
            assert_feature_sources(["apachescore"], table="apachePatientResult")

    def test_the_label_source_cannot_be_a_feature(self):
        with self.assertRaises(BoundaryError):
            assert_feature_sources(["unitdischargeoffset"])

    def test_ordinary_admission_columns_pass(self):
        assert_feature_sources(["age", "gender", "admissionweight", "unitadmitsource"])


class Rung4StayEndingBeforeThePredictionTime(unittest.TestCase):
    def test_a_short_stay_is_not_eligible(self):
        self.assertFalse(is_eligible_duration(612))

    def test_a_short_stay_has_no_label(self):
        with self.assertRaises(CohortError) as caught:
            remaining_stay_days(612)
        message = str(caught.exception)
        self.assertIn("612", message)
        self.assertIn("G3", message)
        self.assertIn(str(PREDICTION_MINUTE), message)

    def test_exactly_the_prediction_minute_is_refused(self):
        # The strict inequality has its own test: a stay ending at exactly
        # minute 1,440 has no remaining stay to predict, and would otherwise
        # enter the label as a hard zero.
        self.assertFalse(is_eligible_duration(1440))
        self.assertTrue(is_eligible_duration(1441))
        with self.assertRaises(CohortError):
            remaining_stay_days(1440)

    def test_the_label_is_days_after_the_prediction_time(self):
        self.assertAlmostEqual(remaining_stay_days(2880), 1.0)
        self.assertAlmostEqual(remaining_stay_days(1440 + 720), 0.5)

    def test_a_blank_discharge_offset_is_not_eligible(self):
        self.assertFalse(is_eligible_duration(""))
        self.assertFalse(is_eligible_duration(None))


class Rung6MetricChosenAfterTheResult(unittest.TestCase):
    def test_a_different_headline_metric_raises(self):
        with self.assertRaises(ProtocolError) as caught:
            assert_headline_metric("median_ae")
        self.assertIn("median_ae", str(caught.exception))

    def test_the_contract_metric_passes(self):
        assert_headline_metric("mean_absolute_error_days")


class CappedAge(unittest.TestCase):
    def test_capped_age_is_a_flagged_floor_not_a_silent_zero(self):
        years, capped = parse_age("> 89")
        self.assertEqual(years, 90)
        self.assertTrue(capped)

    def test_a_blank_age_is_none_and_not_capped(self):
        self.assertEqual(parse_age(""), (None, False))
        self.assertEqual(parse_age(None), (None, False))

    def test_an_ordinary_age_reads_as_a_number(self):
        self.assertEqual(parse_age("64"), (64, False))

    def test_an_unreadable_age_does_not_guess(self):
        self.assertEqual(parse_age("sixty"), (None, False))


if __name__ == "__main__":
    unittest.main()
