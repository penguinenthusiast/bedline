"""The clock, the beds, and the same seed twice.

Two kinds of test here. The first kind checks the arithmetic: that a seed
reproduces, that a warm-up is discarded, that a refused patient does not
appear in the occupancy count, and that mean occupancy obeys Little's law --
the one check in this milestone that compares the code against something
outside itself.

The second kind proves the refusals guard something. Before trusting that the
spreadless source is worth refusing, the test runs it and shows it would have
produced a visibly lower answer. A refusal nobody can see working is a
refusal nobody can trust.
"""

from __future__ import annotations

import inspect
import unittest

import numpy as np

from bedline import simulate
from bedline.contract import (
    HEADLINE_SERVICE_TIMES,
    HOURS_PER_DAY,
    SPREADLESS_SERVICE_TIMES,
    ScenarioError,
)
from bedline.scenario import headline

SHORT = dict(runs=60, recorded_days=120)


def _pool_or_skip(test: unittest.TestCase) -> simulate.Pool:
    if not simulate.PREDICTIONS_PATH.exists():
        test.skipTest("predictions not built; run `uv run bedline model`")
    return simulate.load_pool()


class NothingHereIsFitted(unittest.TestCase):
    """M4 claims to fit nothing. This checks the claim rather than repeating it."""

    def test_the_simulation_imports_no_estimator(self):
        source = inspect.getsource(simulate)
        for forbidden in ("sklearn", "from bedline import model", "from bedline import evaluate"):
            self.assertNotIn(forbidden, source, f"simulate.py reaches for {forbidden}")

    def test_the_audit_imports_no_estimator(self):
        from bedline import occupancy

        source = inspect.getsource(occupancy)
        for forbidden in ("sklearn", "from bedline import model", "evaluate."):
            self.assertNotIn(forbidden, source, f"occupancy.py reaches for {forbidden}")

    def test_the_only_snapshot_read_is_the_hour_profile(self):
        """D4's profile is the single input that is not M3's CSV."""
        source = inspect.getsource(simulate)
        self.assertEqual(source.count("import duckdb"), 1)
        inside = inspect.getsource(simulate.measured_hour_profile)
        self.assertIn("import duckdb", inside)


class TheSameSeedGivesTheSameAnswer(unittest.TestCase):
    def test_two_runs_of_one_seed_are_identical(self):
        pool = _pool_or_skip(self)
        built = headline(**SHORT)
        first = simulate.run_once(built, pool, seed=7)
        second = simulate.run_once(built, pool, seed=7)
        np.testing.assert_array_equal(first.occupancy, second.occupancy)
        self.assertEqual(first.arrivals, second.arrivals)

    def test_two_seeds_give_different_answers(self):
        pool = _pool_or_skip(self)
        built = headline(**SHORT)
        first = simulate.run_once(built, pool, seed=7)
        second = simulate.run_once(built, pool, seed=8)
        self.assertFalse(np.array_equal(first.occupancy, second.occupancy))

    def test_a_whole_scenario_reproduces(self):
        pool = _pool_or_skip(self)
        built = headline(**SHORT)
        self.assertEqual(
            simulate.simulate(built, pool).mean_occupancy,
            simulate.simulate(built, pool).mean_occupancy,
        )

    def test_no_two_runs_inside_a_scenario_share_a_shuffle(self):
        """One draw wearing two hundred hats is still one draw."""
        pool = _pool_or_skip(self)
        outcome = simulate.simulate(headline(**SHORT), pool)
        # Compare the whole daily trace, not its mean: occupancy is an integer
        # count, so two different years can average to the same number by
        # chance. Two identical traces would mean two runs shared a seed.
        traces = {tuple(row.tolist()) for row in outcome.daily}
        self.assertEqual(len(traces), outcome.scenario.runs)


class TheWarmUpIsDiscarded(unittest.TestCase):
    def test_the_recorded_window_is_the_recorded_days(self):
        pool = _pool_or_skip(self)
        built = headline(**SHORT)
        run = simulate.run_once(built, pool, seed=1)
        self.assertEqual(len(run.occupancy), built.recorded_days)

    def test_recording_from_day_zero_gives_a_lower_answer(self):
        """The warm-up is not cosmetic: an empty unit drags the mean down."""
        pool = _pool_or_skip(self)
        built = headline(**SHORT)
        discarded = float(
            np.mean([simulate.run_once(built, pool, seed=s).occupancy.mean() for s in range(20)])
        )
        from_empty = float(
            np.mean(
                [
                    simulate.trace_from_empty(built, pool, seed=s, days=built.recorded_days).mean()
                    for s in range(20)
                ]
            )
        )
        self.assertLess(from_empty, discarded - 0.5)

    def test_a_scenario_cannot_record_from_an_empty_unit(self):
        with self.assertRaises(ScenarioError):
            headline(warm_up_days=0)


class RefusedPatientsLeaveTheCount(unittest.TestCase):
    def test_a_full_unit_refuses_and_counts(self):
        pool = _pool_or_skip(self)
        run = simulate.run_once(headline(beds=10, **SHORT), pool, seed=3)
        self.assertGreater(run.refused, 0)
        self.assertEqual(run.admitted, run.arrivals - run.refused)

    def test_occupancy_never_exceeds_the_bed_count(self):
        pool = _pool_or_skip(self)
        outcome = simulate.simulate(headline(beds=12, **SHORT), pool)
        self.assertLessEqual(int(outcome.daily.max()), 12)

    def test_a_roomy_unit_refuses_nobody_and_matches_the_unconstrained_run(self):
        pool = _pool_or_skip(self)
        roomy = simulate.simulate(headline(beds=200, **SHORT), pool)
        free = simulate.simulate(headline(**SHORT), pool)
        self.assertEqual(int(roomy.refused.sum()), 0)
        self.assertAlmostEqual(roomy.mean_occupancy, free.mean_occupancy, places=6)

    def test_fewer_beds_refuse_more(self):
        pool = _pool_or_skip(self)
        refused = [
            float(simulate.simulate(headline(beds=b, **SHORT), pool).refused.mean())
            for b in (14, 18, 24)
        ]
        self.assertGreater(refused[0], refused[1])
        self.assertGreater(refused[1], refused[2])

    def test_a_full_unit_observes_less_than_it_demands(self):
        """The measurement that makes D5 worth having."""
        pool = _pool_or_skip(self)
        demand = simulate.simulate(headline(**SHORT), pool).mean_occupancy
        observed = simulate.simulate(headline(beds=18, **SHORT), pool).mean_occupancy
        self.assertLess(observed, demand - 1.0)


class LittlesLawHolds(unittest.TestCase):
    def test_mean_occupancy_matches_the_identity(self):
        pool = _pool_or_skip(self)
        built = headline()
        outcome = simulate.simulate(built, pool)
        service = simulate.sampled_service_times(pool, HEADLINE_SERVICE_TIMES)
        implied = simulate.littles_law(built, service)
        self.assertAlmostEqual(outcome.mean_occupancy, implied, delta=0.25)

    def test_it_holds_for_the_control_source_too(self):
        pool = _pool_or_skip(self)
        built = headline(service_times="measured")
        outcome = simulate.simulate(built, pool)
        service = simulate.sampled_service_times(pool, "measured")
        self.assertAlmostEqual(
            outcome.mean_occupancy, simulate.littles_law(built, service), delta=0.25
        )

    def test_doubling_the_arrival_rate_doubles_the_beds(self):
        pool = _pool_or_skip(self)
        one = simulate.simulate(headline(arrivals_per_day=6.0, **SHORT), pool).mean_occupancy
        two = simulate.simulate(headline(arrivals_per_day=12.0, **SHORT), pool).mean_occupancy
        self.assertAlmostEqual(two / one, 2.0, delta=0.08)


class TheRefusedSourceIsWorthRefusing(unittest.TestCase):
    """Run the forbidden thing and show what it would have cost.

    Cohort Atlas found a control that fired on nothing and passed forever.
    This is the check for a dead smoke alarm.
    """

    def test_point_estimates_under_count_the_unit(self):
        pool = _pool_or_skip(self)
        built = headline()
        honest = simulate.simulate(built, pool).mean_occupancy
        spreadless = simulate.simulate(
            built, pool, refused_source=SPREADLESS_SERVICE_TIMES
        ).mean_occupancy
        self.assertLess(spreadless, honest - 5.0)
        self.assertLess(spreadless / honest, 0.75)

    def test_point_estimates_hide_the_days_over_capacity(self):
        pool = _pool_or_skip(self)
        built = headline()
        honest = simulate.simulate(built, pool).days_over(25)
        spreadless = simulate.simulate(
            built, pool, refused_source=SPREADLESS_SERVICE_TIMES
        ).days_over(25)
        self.assertGreater(honest, 0.08)
        self.assertLess(spreadless, 0.01)

    def test_the_refused_route_takes_nothing_else(self):
        pool = _pool_or_skip(self)
        with self.assertRaises(ScenarioError):
            simulate.run_refused_source(
                headline(**SHORT), pool, seed=1, source=HEADLINE_SERVICE_TIMES
            )

    def test_draw_service_times_refuses_the_source_directly(self):
        pool = _pool_or_skip(self)
        with self.assertRaises(ScenarioError):
            simulate.draw_service_times(
                pool,
                np.arange(len(pool)),
                SPREADLESS_SERVICE_TIMES,
                10,
                np.random.default_rng(0),
            )


class TheDrawsAreIndependent(unittest.TestCase):
    def test_a_sampled_stay_is_not_its_own_patient_s_truth(self):
        """Pairing each estimate with its own error would measure nothing."""
        pool = _pool_or_skip(self)
        drawn = simulate.sampled_service_times(pool, HEADLINE_SERVICE_TIMES, draws=20_000)
        self.assertGreater(len(set(np.round(drawn, 6))), 15_000)

    def test_the_control_source_reproduces_the_cohort(self):
        pool = _pool_or_skip(self)
        drawn = simulate.sampled_service_times(pool, "measured", draws=200_000)
        self.assertAlmostEqual(float(drawn.mean()), float(pool.truth.mean()), delta=0.05)

    def test_no_sampled_stay_runs_backwards(self):
        pool = _pool_or_skip(self)
        for source in ("measured", "baseline_spread", HEADLINE_SERVICE_TIMES):
            with self.subTest(source=source):
                drawn = simulate.sampled_service_times(pool, source, draws=50_000)
                self.assertGreaterEqual(float(drawn.min()), 0.0)


class TheWardIsWhoItSays(unittest.TestCase):
    def test_a_quarter_is_a_quarter(self):
        pool = _pool_or_skip(self)
        for mix in ("sicker_quarter", "easier_quarter"):
            with self.subTest(mix=mix):
                self.assertEqual(len(pool.members(mix)), len(pool) // 4)

    def test_the_quarters_do_not_overlap(self):
        pool = _pool_or_skip(self)
        sicker = set(pool.members("sicker_quarter").tolist())
        easier = set(pool.members("easier_quarter").tolist())
        self.assertEqual(sicker & easier, set())

    def test_the_quarters_are_ranked_by_the_estimate_not_the_truth(self):
        """A ward is chosen from what is known at hour 24."""
        pool = _pool_or_skip(self)
        sicker = pool.members("sicker_quarter")
        easier = pool.members("easier_quarter")
        self.assertGreater(pool.predicted[sicker].min(), pool.predicted[easier].max())

    def test_a_sicker_ward_fills_more_beds(self):
        pool = _pool_or_skip(self)
        sicker = simulate.simulate(headline(patient_mix="sicker_quarter", **SHORT), pool)
        easier = simulate.simulate(headline(patient_mix="easier_quarter", **SHORT), pool)
        self.assertGreater(sicker.mean_occupancy, easier.mean_occupancy * 2)


class TheHourProfileIsReadNotInvented(unittest.TestCase):
    def test_a_measured_profile_is_required_at_run_time(self):
        pool = _pool_or_skip(self)
        with self.assertRaises(ScenarioError) as caught:
            simulate.run_once(headline(hour_profile="measured", **SHORT), pool, seed=1)
        self.assertIn("never invented", str(caught.exception))

    def test_a_profile_that_does_not_sum_to_one_is_refused(self):
        pool = _pool_or_skip(self)
        bogus = np.full(HOURS_PER_DAY, 1.0)
        with self.assertRaises(ScenarioError):
            simulate.run_once(
                headline(hour_profile="measured", **SHORT), pool, seed=1, profile=bogus
            )

    def test_a_flat_scenario_needs_no_profile(self):
        pool = _pool_or_skip(self)
        self.assertEqual(len(simulate.run_once(headline(**SHORT), pool, seed=1).occupancy), 120)


class ThePercentilesUseTheDeclaredConvention(unittest.TestCase):
    def test_nearest_rank_not_interpolation(self):
        pool = _pool_or_skip(self)
        outcome = simulate.simulate(headline(**SHORT), pool)
        for share in (0.5, 0.95, 0.99):
            with self.subTest(share=share):
                value = outcome.percentile(share)
                self.assertIn(value, set(outcome.daily.reshape(-1).tolist()))

    def test_the_standard_error_is_smaller_than_one_run_s_spread(self):
        pool = _pool_or_skip(self)
        outcome = simulate.simulate(headline(**SHORT), pool)
        self.assertLess(outcome.standard_error, outcome.run_spread)


class ThePoolIsM3sFile(unittest.TestCase):
    def test_it_holds_one_row_per_stay(self):
        pool = _pool_or_skip(self)
        self.assertEqual(len(set(pool.stay_ids.tolist())), len(pool))

    def test_the_residual_pool_is_the_measured_error(self):
        pool = _pool_or_skip(self)
        rebuilt = np.log1p(pool.truth) - np.log1p(pool.predicted)
        np.testing.assert_allclose(pool.log_residual, rebuilt)

    def test_a_missing_predictions_file_says_what_to_run(self):
        from pathlib import Path

        with self.assertRaises(FileNotFoundError) as caught:
            simulate.load_pool(Path("/nonexistent/predictions.csv"))
        self.assertIn("bedline model", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
