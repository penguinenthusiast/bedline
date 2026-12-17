"""The audit, and the four ways a simulation misleads.

None of these guards against a leak. M4 fits nothing and cannot leak, which
is exactly what makes its failures harder to catch: each one produces a
number that is internally correct and externally meaningless, and no amount
of testing the arithmetic would find them. They are caught by refusing to let
the arithmetic be separated from the premises that produced it.
"""

from __future__ import annotations

import unittest

from bedline import occupancy
from bedline.contract import (
    CONTRACT,
    FORECAST_WORDS,
    MIN_RUNS,
    PATIENT_MIXES,
    SERVICE_TIME_SOURCES,
    SETTLING_DAYS,
    SPREADLESS_SERVICE_TIMES,
    ProtocolError,
    ScenarioError,
    assert_figure_names_its_scenario,
    assert_interval_carries_its_sensitivity,
    assert_not_a_forecast,
)
from bedline.scenario import headline


def _report_or_skip(test: unittest.TestCase) -> dict:
    if not occupancy.REPORT_PATH.exists():
        test.skipTest("simulation audit not built; run `uv run bedline simulate`")
    return occupancy.load_report()


class ARefusalIsCheckedByRunningWhatItRefuses(unittest.TestCase):
    """Rung 3, measured rather than asserted."""

    def test_the_audit_publishes_the_figure_the_refusal_prevents(self):
        report = _report_or_skip(self)
        rows = report["by_service_time"]
        spreadless = rows[SPREADLESS_SERVICE_TIMES]
        honest = rows["model_spread"]
        self.assertTrue(spreadless["refused_by_contract"])
        self.assertLess(spreadless["mean_occupancy_beds"], honest["mean_occupancy_beds"] - 5.0)

    def test_the_refusal_message_quotes_a_real_measurement(self):
        report = _report_or_skip(self)
        with self.assertRaises(ScenarioError) as caught:
            headline(service_times=SPREADLESS_SERVICE_TIMES)
        quoted = float(str(caught.exception).split("measured at ")[1].split(" beds")[0])
        measured = report["by_service_time"][SPREADLESS_SERVICE_TIMES]["mean_occupancy_beds"]
        self.assertAlmostEqual(quoted, measured, delta=0.2)

    def test_dropping_the_spread_outweighs_swapping_the_model(self):
        """The ordering the whole milestone rests on."""
        report = _report_or_skip(self)
        moves = report["what_moves_the_answer_beds"]
        self.assertGreater(moves["dropping_the_spread"], 10 * moves["swapping_the_whole_model"])
        self.assertGreater(moves["arrival_rate_by_10_pct"], moves["swapping_the_whole_model"])


class NoFigureLosesItsAssumptions(unittest.TestCase):
    """Rung 1: a result detached from its premises is half a finding."""

    def test_every_occupancy_figure_names_its_scenario(self):
        report = _report_or_skip(self)
        for section in ("by_service_time", "capacity_curve"):
            for key, row in report[section].items():
                if not isinstance(row, dict):
                    continue
                with self.subTest(section=section, row=key):
                    assert_figure_names_its_scenario(row)
                    self.assertIn("arrivals_per_day", row["scenario"])

    def test_a_figure_without_a_scenario_is_refused(self):
        with self.assertRaises(ScenarioError) as caught:
            assert_figure_names_its_scenario({"mean_occupancy_beds": 20.4})
        self.assertIn("names the assumptions", str(caught.exception))

    def test_the_assumptions_are_inside_the_figure_not_beside_it(self):
        report = _report_or_skip(self)
        row = report["by_service_time"]["model_spread"]
        self.assertIn("scenario", row)
        self.assertEqual(row["scenario"]["service_times"], "model_spread")


class RepetitionsAreNotConfidence(unittest.TestCase):
    """Rung 2: two hundred runs are certain about the draws and nothing else."""

    def test_the_interval_is_published_with_its_sensitivity(self):
        report = _report_or_skip(self)
        assert_interval_carries_its_sensitivity(report["repetitions"])

    def test_an_interval_without_its_sensitivity_is_refused(self):
        with self.assertRaises(ScenarioError) as caught:
            assert_interval_carries_its_sensitivity({"standard_error_beds": 0.05})
        self.assertIn("about the draws", str(caught.exception))

    def test_the_assumption_dwarfs_the_monte_carlo_noise(self):
        report = _report_or_skip(self)
        rep = report["repetitions"]
        self.assertGreater(rep["arrival_sensitivity_beds"], 20 * rep["standard_error_beds"])


class TheReportDoesNotCallItselfAForecast(unittest.TestCase):
    """Rung 4: the habit, not the code path."""

    def test_the_audit_carries_the_permitted_output(self):
        report = _report_or_skip(self)
        self.assertEqual(report["permitted_output"], CONTRACT.permitted_output)

    def test_it_says_why_no_validation_is_possible(self):
        report = _report_or_skip(self)
        self.assertIn("no date", report["no_validation"])

    def test_a_report_describing_itself_as_a_forecast_is_refused(self):
        for word in FORECAST_WORDS:
            with self.subTest(word=word), self.assertRaises(ProtocolError):
                assert_not_a_forecast(f"this report is a {word} of the medical unit")

    def test_ordinary_prose_passes(self):
        assert_not_a_forecast("explicitly simulated occupancy under declared assumptions")


class TheDeclaredConstantsStillMatchTheMeasurement(unittest.TestCase):
    """A constant that decides admissibility may not drift away from its data."""

    def test_the_minimum_run_count_sits_above_what_is_measured(self):
        report = _report_or_skip(self)
        rep = report["repetitions"]
        self.assertGreaterEqual(MIN_RUNS, rep["runs_for_a_tenth_of_a_bed"])
        self.assertTrue(rep["contract_sits_above_the_measurement"])

    def test_the_settling_time_sits_above_what_is_measured(self):
        report = _report_or_skip(self)
        warm = report["warm_up"]
        self.assertGreaterEqual(SETTLING_DAYS, warm["first_day_it_stays_within_2_pct"])

    def test_the_warm_up_trace_is_quiet_enough_to_answer_the_question(self):
        """The answer is defined against 2%; the trace's own noise must be under it."""
        report = _report_or_skip(self)
        self.assertLess(report["warm_up"]["trace_noise_pct"], 0.5)


class TheCaseMixIsWhyTheModelIsHere(unittest.TestCase):
    def test_the_model_free_method_is_fine_on_the_average_ward(self):
        report = _report_or_skip(self)
        whole = report["case_mix"]["whole_cohort"]
        self.assertAlmostEqual(whole["cohort_resampling_error_pct"], 0.0, delta=0.5)

    def test_and_badly_wrong_on_a_ward_that_is_not_average(self):
        report = _report_or_skip(self)
        for mix in ("sicker_quarter", "easier_quarter"):
            with self.subTest(mix=mix):
                row = report["case_mix"][mix]
                self.assertGreater(abs(row["cohort_resampling_error_pct"]), 30.0)
                self.assertLess(abs(row["model_spread_error_pct"]), 6.0)

    def test_every_declared_mix_is_measured(self):
        report = _report_or_skip(self)
        self.assertEqual(set(report["case_mix"]), set(PATIENT_MIXES))


class TheSamplerBiasIsPublishedNotCorrected(unittest.TestCase):
    """D3: the obvious correction loses, so neither is applied."""

    def test_the_pool_that_ships_is_the_one_m3_measured(self):
        report = _report_or_skip(self)
        bias = report["sampler_bias"]
        self.assertTrue(bias["as_measured"]["ships"])
        self.assertFalse(bias["mean_centred"]["ships"])
        self.assertFalse(bias["median_centred"]["ships"])

    def test_median_centring_makes_every_column_worse(self):
        report = _report_or_skip(self)
        bias = report["sampler_bias"]
        self.assertGreater(
            abs(bias["median_centred"]["median_bias_pct"]),
            abs(bias["as_measured"]["median_bias_pct"]),
        )
        self.assertGreater(
            abs(bias["median_centred"]["mean_bias_pct"]),
            4 * abs(bias["as_measured"]["mean_bias_pct"]),
        )

    def test_the_bias_is_reported_rather_than_hidden(self):
        report = _report_or_skip(self)
        self.assertIn("median_bias_pct", report["sampler_bias"]["as_measured"])


class TheMeasuredDetailThatDoesNotMatter(unittest.TestCase):
    def test_the_admission_hour_really_does_swing(self):
        report = _report_or_skip(self)
        self.assertGreater(report["arrival_hour"]["busiest_to_quietest_ratio"], 3.0)

    def test_and_changes_the_answer_by_less_than_an_arrival_error(self):
        report = _report_or_skip(self)
        hour = abs(report["arrival_hour"]["moves_the_answer_beds"])
        arrivals = report["what_moves_the_answer_beds"]["arrival_rate_by_10_pct"]
        self.assertLess(hour, arrivals / 4)

    def test_the_profile_is_twenty_four_shares_summing_to_one(self):
        report = _report_or_skip(self)
        shares = report["arrival_hour"]["share_by_hour_pct"]
        self.assertEqual(len(shares), 24)
        self.assertAlmostEqual(sum(shares), 100.0, delta=0.5)


class AFullUnitUnderstatesItsOwnDemand(unittest.TestCase):
    def test_fewer_beds_mean_more_refusals(self):
        report = _report_or_skip(self)
        curve = report["capacity_curve"]
        refused = [curve[b]["patients_refused_per_year"] for b in sorted(curve, key=int)]
        self.assertEqual(refused, sorted(refused, reverse=True))

    def test_the_observed_occupancy_climbs_towards_the_demand(self):
        report = _report_or_skip(self)
        curve = report["capacity_curve"]
        observed = [curve[b]["mean_occupancy_beds"] for b in sorted(curve, key=int)]
        self.assertEqual(observed, sorted(observed))
        self.assertLess(
            observed[-1], report["by_service_time"]["model_spread"]["mean_occupancy_beds"] + 0.1
        )

    def test_the_shortage_reads_back_as_spare_capacity(self):
        report = _report_or_skip(self)
        hides = report["refusals_hide_demand"]
        self.assertGreater(hides["understated_by_beds"], 1.0)
        self.assertGreater(hides["patients_refused_per_year"], 100)


class LittlesLawIsTheOnlyExternalCheck(unittest.TestCase):
    def test_the_identity_and_the_simulation_agree(self):
        report = _report_or_skip(self)
        self.assertLess(abs(report["littles_law"]["difference_pct"]), 1.0)

    def test_and_it_says_what_it_does_not_check(self):
        report = _report_or_skip(self)
        self.assertIn("never the assumptions", report["littles_law"]["what_it_checks"])


class TheAuditIsComplete(unittest.TestCase):
    def test_every_declared_source_is_measured(self):
        report = _report_or_skip(self)
        for source in SERVICE_TIME_SOURCES:
            self.assertIn(source, report["by_service_time"])

    def test_the_bed_day_concentration_is_published(self):
        report = _report_or_skip(self)
        beds = report["bed_days"]
        self.assertGreater(beds["tail_share_of_bed_days_pct"], 5 * beds["tail_share_of_stays_pct"])

    def test_it_states_that_nothing_is_fitted(self):
        report = _report_or_skip(self)
        self.assertIn("fits nothing", report["nothing_is_fitted"])

    def test_an_arrival_is_defined_as_the_prediction_moment(self):
        report = _report_or_skip(self)
        self.assertIn("1440", report["arrival_means"])

    def test_a_missing_audit_says_what_to_run(self):
        from pathlib import Path

        with self.assertRaises(FileNotFoundError) as caught:
            occupancy.load_report(Path("/nonexistent/simulation-audit.json"))
        self.assertIn("bedline simulate", str(caught.exception))

    def test_the_whole_audit_rebuilds_in_under_a_minute(self):
        report = _report_or_skip(self)
        self.assertLess(report["runtime"]["seconds_for_the_whole_audit"], 60)


if __name__ == "__main__":
    unittest.main()
