"""A scenario is the assumptions, and it is complete or it does not exist.

M4 fits nothing, so it cannot leak, and every test in this file guards
something subtler: a number that is internally correct and externally
meaningless. The first of Plan 04's four ways to mislead is a result detached
from the premises that produced it, and these tests are what makes that
detachment impossible rather than merely discouraged.
"""

from __future__ import annotations

import json
import unittest

from bedline import scenario as scenario_module
from bedline.contract import (
    DEFAULT_RUNS,
    HEADLINE_SERVICE_TIMES,
    MIN_RUNS,
    PATIENT_MIXES,
    REQUIRED_ASSUMPTIONS,
    SERVICE_TIME_SOURCES,
    SETTLING_DAYS,
    SPREADLESS_SERVICE_TIMES,
    ScenarioError,
    assert_scenario_is_complete,
)
from bedline.scenario import Scenario, headline


class AnAssumptionCannotBeLeftUnstated(unittest.TestCase):
    def test_every_required_assumption_has_no_default(self):
        for name in REQUIRED_ASSUMPTIONS:
            with self.subTest(assumption=name):
                field = Scenario.model_fields[name]
                self.assertTrue(
                    field.is_required(),
                    f"{name} carries a default; a bed count nobody chose is still a claim",
                )

    def test_a_missing_assumption_refuses(self):
        for name in REQUIRED_ASSUMPTIONS:
            fields = {k: v for k, v in headline().model_dump().items() if k != name}
            with self.subTest(missing=name), self.assertRaises(Exception) as caught:
                Scenario(**fields)
            self.assertIn(name, str(caught.exception))

    def test_the_completeness_check_names_what_is_missing(self):
        with self.assertRaises(ScenarioError) as caught:
            assert_scenario_is_complete(["arrivals_per_day", "seed"])
        message = str(caught.exception)
        for name in ("beds", "patient_mix", "service_times", "runs"):
            self.assertIn(name, message)

    def test_a_misspelled_assumption_is_an_error_not_a_shrug(self):
        with self.assertRaises(Exception):
            headline(arrival_per_day=8.0)

    def test_a_scenario_is_frozen(self):
        built = headline()
        with self.assertRaises(Exception):
            built.beds = 40

    def test_replace_returns_a_new_validated_scenario(self):
        built = headline()
        other = built.replace(beds=40)
        self.assertEqual(built.beds, None)
        self.assertEqual(other.beds, 40)
        with self.assertRaises(ScenarioError):
            built.replace(runs=2)


class TheAssumptionsTravelWithTheAnswer(unittest.TestCase):
    def test_assumptions_name_every_required_field(self):
        stated = headline().assumptions()
        for name in REQUIRED_ASSUMPTIONS:
            self.assertIn(name, stated)

    def test_assumptions_say_what_happens_when_the_unit_is_full(self):
        self.assertIn("refuse", headline().assumptions()["when_full"])

    def test_assumptions_survive_a_round_trip_through_json(self):
        stated = headline().assumptions()
        self.assertEqual(stated, json.loads(json.dumps(stated)))


class SourcesWithoutSpreadAreRefused(unittest.TestCase):
    def test_the_spreadless_source_cannot_live_inside_a_scenario(self):
        with self.assertRaises(ScenarioError) as caught:
            headline(service_times=SPREADLESS_SERVICE_TIMES)
        self.assertIn("no spread", str(caught.exception))

    def test_model_construct_does_not_skip_the_refusal(self):
        """The usual escape hatch out of pydantic validation is closed here.

        ``model_construct`` skips field validation, and a reader reaching for
        it would be reaching past the one refusal that matters most. The
        check lives in ``model_post_init``, which it does not skip.
        """
        fields = {**headline().model_dump(), "service_times": SPREADLESS_SERVICE_TIMES}
        with self.assertRaises(ScenarioError):
            Scenario.model_construct(**fields)

    def test_an_undeclared_source_is_refused_by_name(self):
        with self.assertRaises(ScenarioError) as caught:
            headline(service_times="gamma_fitted")
        self.assertIn("gamma_fitted", str(caught.exception))

    def test_the_three_runnable_sources_all_build(self):
        runnable = [s for s in SERVICE_TIME_SOURCES if s != SPREADLESS_SERVICE_TIMES]
        self.assertEqual(len(runnable), 3)
        for source in runnable:
            with self.subTest(source=source):
                self.assertEqual(headline(service_times=source).service_times, source)


class TheMeasurementWindowIsChecked(unittest.TestCase):
    def test_too_few_runs_is_refused(self):
        with self.assertRaises(ScenarioError) as caught:
            headline(runs=MIN_RUNS - 1)
        self.assertIn("standard error", str(caught.exception))

    def test_the_minimum_run_count_is_accepted(self):
        self.assertEqual(headline(runs=MIN_RUNS).runs, MIN_RUNS)

    def test_too_short_a_warm_up_is_refused(self):
        with self.assertRaises(ScenarioError) as caught:
            headline(warm_up_days=SETTLING_DAYS - 1)
        self.assertIn("settled", str(caught.exception))

    def test_the_default_run_count_clears_the_minimum(self):
        self.assertGreaterEqual(DEFAULT_RUNS, MIN_RUNS)

    def test_the_default_warm_up_clears_the_settling_time(self):
        self.assertGreaterEqual(headline().warm_up_days, SETTLING_DAYS)


class TheWardItselfIsChecked(unittest.TestCase):
    def test_an_undeclared_mix_is_refused(self):
        with self.assertRaises(ScenarioError):
            headline(patient_mix="the_sickest_few")

    def test_every_declared_mix_builds(self):
        for mix in PATIENT_MIXES:
            with self.subTest(mix=mix):
                self.assertEqual(headline(patient_mix=mix).patient_mix, mix)

    def test_a_unit_with_no_beds_is_refused(self):
        with self.assertRaises(ScenarioError):
            headline(beds=0)

    def test_no_beds_stated_means_unconstrained_not_zero(self):
        self.assertIsNone(headline().beds)

    def test_a_negative_arrival_rate_is_refused(self):
        with self.assertRaises(Exception):
            headline(arrivals_per_day=-1.0)

    def test_an_undeclared_hour_profile_is_refused(self):
        with self.assertRaises(ScenarioError):
            headline(hour_profile="weekday")


class TheDeclaredScenariosAreCommitted(unittest.TestCase):
    def test_the_file_exists_and_every_entry_validates(self):
        if not scenario_module.SCENARIOS_PATH.exists():
            self.skipTest("scenarios not written; run `uv run bedline simulate`")
        scenarios = scenario_module.declared()
        self.assertGreater(len(scenarios), 5)
        self.assertEqual(len({s.name for s in scenarios}), len(scenarios))

    def test_the_file_says_why_it_is_in_version_control(self):
        if not scenario_module.SCENARIOS_PATH.exists():
            self.skipTest("scenarios not written")
        raw = json.loads(scenario_module.SCENARIOS_PATH.read_text(encoding="utf-8"))
        self.assertIn("disagree", raw["note"])

    def test_no_committed_scenario_uses_a_spreadless_source(self):
        if not scenario_module.SCENARIOS_PATH.exists():
            self.skipTest("scenarios not written")
        for built in scenario_module.declared():
            self.assertNotEqual(built.service_times, SPREADLESS_SERVICE_TIMES)

    def test_the_headline_scenario_uses_the_contract_source(self):
        self.assertEqual(headline().service_times, HEADLINE_SERVICE_TIMES)


if __name__ == "__main__":
    unittest.main()
