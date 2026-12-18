"""Numbers typed into prose must still match the data that produced them.

This is the lesson the four finished projects in this portfolio each learned
the hard way: figures computed in code stayed correct, figures typed into
README files and case studies drifted away from them. Bedline starts with the
check rather than retrofitting it.

reports/cohort-audit.json, reports/feature-audit.json, reports/model-audit.json
and reports/simulation-audit.json are together the single source for every
quantity. Two checks run in opposite directions:

  * every published figure must appear in the prose, formatted as published;
  * every grouped number in the prose (1,234 and larger) must be a figure the
    report holds -- so adding a number to prose without adding it to the audit
    is itself a failure.

The status pill gets the same treatment, because a plan claiming to be
approved or built while the repository says otherwise is the same defect
wearing different clothes.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from typing import Any

from bedline import audit, coverage, evaluate, occupancy

REPO_ROOT = audit.REPO_ROOT
README = REPO_ROOT / "README.md"
CASE_STUDY = REPO_ROOT / "docs" / "case-study.html"
PLANS_DIR = REPO_ROOT / "docs" / "plans"

#: Plans whose figures are measurements taken while the plan was being written,
#: not results a committed report reproduces. A plan may sit here only while it
#: is unbuilt; `PendingPlansAreDeclared` below makes this list and the status
#: pills agree, so a plan cannot be marked built while its figures go unchecked,
#: and cannot be quietly exempted while claiming to be finished.
PENDING_PLANS: set[str] = set()

#: Pills a plan is allowed to wear, newest state last.
PILL_VOCABULARY = (
    "Awaiting your approval",
    "Approved · M1 in progress",
    "M1 built · cohort audited",
    "Approved · M2 in progress",
    "M2 built · features and folds",
    "Approved · M3 in progress",
    "M3 built · model and intervals",
    "Approved · M4 in progress",
    "M4 built · scenarios and capacity",
)

#: Numbers that are allowed in prose without being audit figures: calendar
#: years, the contract constants that are decisions rather than findings, and
#: the offsets in the sample error messages the plans print. Those are minutes
#: in an invented stay -- 1,441 is one minute past the boundary, 4,320 is day
#: three, 5,760 day four -- written to show what a refusal reads like. They are
#: listed one by one rather than exempting code blocks wholesale, so that a real
#: figure smuggled into an example still fails the check.
ALLOWED_NON_FIGURES = {1440, 1441, 2014, 2015, 2026, 2027, 4320, 5760, 8215}

#: (dotted path into the report, format spec, documents that must carry it)
PUBLISHED: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("source_rows.unit_stays", "{:,}", ("readme", "plan", "case")),
    ("cohort.stays", "{:,}", ("readme", "plan", "case")),
    ("cohort.patients", "{:,}", ("readme", "plan", "case")),
    ("cohort.hospital_stays", "{:,}", ("plan",)),
    ("cohort.hospitals", "{:,}", ("plan", "case")),
    ("cohort.patients_with_more_than_one_stay", "{:,}", ("plan",)),
    ("cohort.exit_alive", "{:,}", ("plan",)),
    ("cohort.exit_died_in_unit", "{:,}", ("plan",)),
    ("cohort.hospital_deaths", "{:,}", ("plan",)),
    ("cohort.age_capped_in_cohort", "{:,}", ("plan",)),
    ("label.median_days", "{:.2f}", ("readme", "plan")),
    ("label.mean_days", "{:.2f}", ("plan",)),
    ("label.p75_days", "{:.2f}", ("plan",)),
    ("label.p90_days", "{:.2f}", ("plan",)),
    ("label.p95_days", "{:.2f}", ("plan",)),
    ("label.max_days", "{:.2f}", ("plan",)),
    ("label.over_a_further_week", "{:,}", ("plan",)),
    ("median_baseline.mean_absolute_error_days", "{:.2f}", ("readme", "plan")),
    ("lab_table.rows_total", "{:,}", ("plan",)),
    ("lab_table.before_unit_admission", "{:,}", ("plan",)),
    ("lab_table.after_unit_discharge", "{:,}", ("plan",)),
    ("measurement_rate.busiest_hour_results", "{:,}", ("plan",)),
    ("measurement_rate.quietest_hour_results", "{:,}", ("plan",)),
    ("first_day_density.median_results_per_stay", "{:,}", ("plan",)),
    ("first_day_density.median_distinct_names_per_stay", "{:,}", ("plan",)),
    # M2. The feature table, the folds, and the two measurements that decided
    # the shape of the table against what Plan 01 had sketched.
    ("features.feature_table.rows", "{:,}", ("readme", "plan")),
    ("features.feature_table.columns", "{:d}", ("readme", "plan", "case")),
    ("features.cell_shape.stay_and_test_pairs", "{:,}", ("readme", "plan")),
    ("features.cell_shape.pairs_with_one_result", "{:,}", ("readme", "plan")),
    ("features.cell_shape.share_with_one_result", "{:.1f}", ("readme", "plan")),
    ("features.lab_coverage.distinct_labnames_in_window", "{:d}", ("plan",)),
    ("features.lab_coverage.count_clearing_threshold", "{:d}", ("readme", "plan")),
    (
        "features.vital_coverage.heartrate_readings_per_stay.median_readings",
        "{:.0f}",
        ("readme", "plan"),
    ),
    ("features.missingness.rows_with_no_blank_at_all", "{:,}", ("readme", "plan", "case")),
    ("features.splits.hospital_holdout.hospitals_held_out", "{:d}", ("plan",)),
    ("features.splits.hospital_holdout.stays_held_out", "{:,}", ("plan",)),
    ("features.splits.hospital_holdout.share_of_cohort", "{:.1f}", ("plan",)),
    ("features.splits.hospital_holdout.patients_at_more_than_one_hospital", "{:d}", ("plan",)),
    ("features.pre_admission_sensitivity.rows_before_unit_admission", "{:,}", ("plan", "case")),
    ("features.pre_admission_sensitivity.share_predating_this_hospital_stay", "{:.1f}", ("plan",)),
    ("features.pre_admission_sensitivity.earliest_offset_days", "{:.1f}", ("plan",)),
    # M3. The headline figure is published with the decomposition that
    # qualifies it, never on its own -- D5 is a decision about the write-up as
    # much as about the report, and these pairs are how it is enforced.
    ("model.headline.model_mean_absolute_error_days", "{:.2f}", ("readme", "plan", "case")),
    ("model.headline.baseline_mean_absolute_error_days", "{:.2f}", ("readme", "plan", "case")),
    ("model.headline.gain_hours", "{:.2f}", ("readme", "plan", "case")),
    ("model.headline.gain_percent", "{:.1f}", ("readme", "plan", "case")),
    ("model.headline.stays_closer_percent", "{:.1f}", ("readme", "plan", "case")),
    ("model.headline.folds_won", "{:d}", ("plan",)),
    ("model.tail.tail_stays", "{:d}", ("readme", "plan", "case")),
    ("model.tail.tail_share", "{:.1f}", ("plan", "case")),
    ("model.tail.tail_baseline_mae", "{:.2f}", ("readme", "plan", "case")),
    ("model.tail.tail_model_mae", "{:.2f}", ("readme", "plan", "case")),
    ("model.tail.rest_stays", "{:,}", ("readme", "plan", "case")),
    ("model.hospital_holdout.stays", "{:d}", ("plan",)),
    ("model.hospital_holdout.baseline_mae", "{:.2f}", ("plan",)),
    ("model.hospital_holdout.model_mae", "{:.2f}", ("plan",)),
    ("model.tail_classifier.roc_auc", "{:.3f}", ("readme", "plan")),
    ("model.tail_classifier.precision_at_k", "{:.1f}", ("plan",)),
    ("model.tail_classifier.base_rate", "{:.1f}", ("plan",)),
    ("model.tail_classifier.lift_over_base_rate", "{:.1f}", ("plan",)),
    # M4. The ordering the milestone exists to publish, and the two figures
    # that give it its shape: what the spread is worth, and what the whole
    # fitted model is worth. Neither is quotable without the other.
    (
        "simulation.what_moves_the_answer_beds.dropping_the_spread",
        "{:.2f}",
        ("readme", "plan", "case"),
    ),
    (
        "simulation.what_moves_the_answer_beds.swapping_the_whole_model",
        "{:.2f}",
        ("readme", "plan", "case"),
    ),
    (
        "simulation.what_moves_the_answer_beds.arrival_rate_by_10_pct",
        "{:.2f}",
        ("readme", "plan", "case"),
    ),
    (
        "simulation.by_service_time.measured.mean_occupancy_beds",
        "{:.2f}",
        ("readme", "plan", "case"),
    ),
    ("simulation.by_service_time.baseline_spread.mean_occupancy_beds", "{:.2f}", ("plan",)),
    (
        "simulation.by_service_time.model_spread.mean_occupancy_beds",
        "{:.2f}",
        ("readme", "plan", "case"),
    ),
    (
        "simulation.by_service_time.model_point.mean_occupancy_beds",
        "{:.2f}",
        ("readme", "plan", "case"),
    ),
    (
        "simulation.by_service_time.model_point.days_over_nominal_beds_pct",
        "{:.2f}",
        ("plan", "case"),
    ),
    ("simulation.bed_days.tail_share_of_bed_days_pct", "{:.1f}", ("readme", "plan")),
    (
        "simulation.case_mix.sicker_quarter.what_actually_happens_beds",
        "{:.2f}",
        ("readme", "plan", "case"),
    ),
    (
        "simulation.case_mix.sicker_quarter.cohort_resampling_error_pct",
        "{:.1f}",
        ("readme", "plan", "case"),
    ),
    (
        "simulation.case_mix.sicker_quarter.model_spread_error_pct",
        "{:.1f}",
        ("readme", "plan", "case"),
    ),
    ("simulation.case_mix.easier_quarter.cohort_resampling_error_pct", "{:.1f}", ("plan",)),
    ("simulation.sampler_bias.as_measured.median_bias_pct", "{:.1f}", ("plan", "case")),
    ("simulation.sampler_bias.median_centred.median_bias_pct", "{:.1f}", ("plan", "case")),
    ("simulation.repetitions.spread_of_one_run_beds", "{:.2f}", ("plan",)),
    (
        "simulation.refusals_hide_demand.observed_occupancy_beds",
        "{:.2f}",
        ("readme", "plan", "case"),
    ),
    (
        "simulation.refusals_hide_demand.patients_refused_per_year",
        "{:,.0f}",
        ("readme", "plan", "case"),
    ),
    ("simulation.littles_law.implied_beds", "{:.2f}", ("plan", "case")),
)


def reports() -> dict[str, Any]:
    """Every audit as one tree. M1 figures keep their paths; M2 figures sit
    under `features`, M3 under `model` and M4 under `simulation`, so a path
    says which milestone produced the number."""
    return {
        **audit.load_report(),
        "features": coverage.load_report(),
        "model": evaluate.load_report(),
        "simulation": occupancy.load_report(),
    }


def plans() -> list[Path]:
    return sorted(PLANS_DIR.glob("plan-*.html"))


def pills_in(html: str) -> list[str]:
    return [
        match.strip()
        for match in re.findall(r'<span class="pill (?:wait|approved)[^"]*">([^<]+)</span>', html)
    ]


def claims_built(html: str) -> bool:
    return any("built" in pill.lower() for pill in pills_in(html))


def strip_markup(html: str) -> str:
    """Drop tags and their attributes, so SVG path data cannot be mistaken
    for prose. `d="M475,147 …"` would otherwise read as the number 475,147."""
    without_style = re.sub(r"<style\b.*?</style>", " ", html, flags=re.S | re.I)
    without_script = re.sub(r"<script\b.*?</script>", " ", without_style, flags=re.S | re.I)
    return re.sub(r"<[^>]*>", " ", without_script)


def dig(report: dict[str, Any], path: str) -> Any:
    value: Any = report
    for key in path.split("."):
        value = value[key]
    return value


def collect_report_numbers(value: Any, into: set[int]) -> set[int]:
    if isinstance(value, bool):
        return into
    if isinstance(value, int):
        into.add(value)
    elif isinstance(value, float):
        into.add(int(value))
        into.add(round(value))
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key.isdigit():
                into.add(int(key))
            collect_report_numbers(item, into)
    elif isinstance(value, list):
        for item in value:
            collect_report_numbers(item, into)
    return into


class ReportIsPresent(unittest.TestCase):
    def test_the_audit_report_is_committed(self):
        self.assertTrue(
            audit.REPORT_PATH.exists(),
            f"{audit.REPORT_PATH} is the single source for every published figure; "
            "run `uv run bedline audit`",
        )

    def test_the_feature_audit_is_committed(self):
        self.assertTrue(
            coverage.REPORT_PATH.exists(),
            f"{coverage.REPORT_PATH} holds every M2 figure; run `uv run bedline features`",
        )

    def test_the_reports_are_valid_json_and_name_their_milestones(self):
        report = json.loads(audit.REPORT_PATH.read_text(encoding="utf-8"))
        self.assertEqual(report["milestone"], "M1")
        self.assertTrue(report["fits_nothing"])
        feature = json.loads(coverage.REPORT_PATH.read_text(encoding="utf-8"))
        self.assertEqual(feature["milestone"], "M2")
        self.assertFalse(feature["fits_anything"])

    def test_both_reports_describe_the_same_snapshot(self):
        """A figure from one snapshot and a figure from another must never sit
        in the same sentence."""
        self.assertEqual(
            json.loads(audit.REPORT_PATH.read_text(encoding="utf-8"))["snapshot"]["snapshot_id"],
            json.loads(coverage.REPORT_PATH.read_text(encoding="utf-8"))["snapshot_id"],
        )

    def test_the_feature_table_covers_the_audited_cohort(self):
        """The two reports agree on how many stays there are, or one is stale."""
        self.assertEqual(
            coverage.load_report()["feature_table"]["rows"],
            audit.load_report()["cohort"]["stays"],
        )


class PublishedFiguresAppearInProse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = reports()
        cls.documents = {
            "readme": README.read_text(encoding="utf-8"),
            "case": strip_markup(CASE_STUDY.read_text(encoding="utf-8")),
        }
        for plan in plans():
            if plan.name in PENDING_PLANS:
                continue
            cls.documents[f"plan:{plan.name}"] = strip_markup(plan.read_text(encoding="utf-8"))

    def _plans(self) -> dict[str, str]:
        return {k: v for k, v in self.documents.items() if k.startswith("plan:")}

    def test_each_published_figure_is_written_as_the_report_has_it(self):
        for path, spec, where in PUBLISHED:
            rendered = spec.format(dig(self.report, path))
            pattern = re.compile(rf"(?<![\d.,]){re.escape(rendered)}(?![\d])")
            if "readme" in where:
                self.assertRegex(
                    self.documents["readme"],
                    pattern,
                    f"README.md does not carry {path} = {rendered}",
                )
            if "plan" in where:
                self.assertTrue(
                    any(pattern.search(text) for text in self._plans().values()),
                    f"no plan carries {path} = {rendered}",
                )
            if "case" in where:
                self.assertRegex(
                    self.documents["case"],
                    pattern,
                    f"docs/case-study.html does not carry {path} = {rendered}",
                )


class ProseCarriesNoFigureTheAuditLacks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.known = collect_report_numbers(reports(), set()) | ALLOWED_NON_FIGURES

    def _grouped_numbers(self, text: str) -> set[int]:
        return {
            int(match.replace(",", ""))
            for match in re.findall(r"(?<![\d.])\d{1,3}(?:,\d{3})+(?![\d])", text)
        }

    def test_readme(self):
        unknown = sorted(self._grouped_numbers(README.read_text(encoding="utf-8")) - self.known)
        self.assertEqual(
            unknown, [], f"README.md quotes figures the audit report does not hold: {unknown}"
        )

    def test_case_study(self):
        text = strip_markup(CASE_STUDY.read_text(encoding="utf-8"))
        unknown = sorted(self._grouped_numbers(text) - self.known)
        self.assertEqual(
            unknown, [], f"the case study quotes figures the audit does not hold: {unknown}"
        )

    def test_every_plan(self):
        for plan in plans():
            if plan.name in PENDING_PLANS:
                continue
            text = strip_markup(plan.read_text(encoding="utf-8"))
            unknown = sorted(self._grouped_numbers(text) - self.known)
            self.assertEqual(
                unknown, [], f"{plan.name} quotes figures the audit does not hold: {unknown}"
            )


class ScreenReaderTextAgreesWithWhatIsShown(unittest.TestCase):
    """`strip_markup` drops attributes, so every other test here is blind to the
    text a screen reader speaks. A figure in an aria-label, alt or title must
    appear in the visible text of the same section, or the two audiences are
    told different numbers. The opening scene once said 19.88 to a screen
    reader and 20.36 to everyone else; 19.88 is a real figure, so nothing
    else here could notice it was attached to the wrong claim."""

    FIGURE = re.compile(r"\d+\.\d+|\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?%")
    SPOKEN = re.compile(r'\b(?:aria-label|alt|title)="([^"]*)"')

    def test_every_spoken_figure_is_also_shown(self):
        html = CASE_STUDY.read_text(encoding="utf-8")
        sections = re.findall(r"<section\b.*?</section>", html, flags=re.S)
        self.assertGreater(len(sections), 0)
        checked = 0
        for section in sections:
            shown = strip_markup(section)
            for spoken in self.SPOKEN.findall(section):
                for figure in self.FIGURE.findall(spoken):
                    checked += 1
                    with self.subTest(figure=figure, spoken=spoken[:80]):
                        self.assertRegex(shown, rf"(?<![\d.,]){re.escape(figure)}(?![\d])")
        self.assertGreater(checked, 0, "no spoken figures found; the pattern has gone stale")


class CorrectionsReachTheReportTheyCorrect(unittest.TestCase):
    """Each milestone keeps a list of figures it published and later recomputed,
    so a correction stays on the record instead of being overwritten in silence.
    The list lives in the module; the committed report is where a reader finds
    it. In M3 the two fell out of step -- the module held three corrections and
    the committed audit held none, because the report was written before the
    list was filled and never rebuilt. Every other figure in that file still
    reproduced exactly, which is what made it invisible: the only thing stale
    was the record of what had already been wrong."""

    SOURCES = (
        ("cohort-audit", audit.SUPERSEDED_FIGURES, audit.load_report),
        ("feature-audit", coverage.SUPERSEDED_FIGURES, coverage.load_report),
        ("model-audit", evaluate.SUPERSEDED_FIGURES, evaluate.load_report),
    )

    def test_the_committed_report_carries_every_correction_the_code_declares(self):
        for name, declared, load in self.SOURCES:
            with self.subTest(report=name):
                self.assertEqual(
                    list(load()["superseded_figures"]),
                    [dict(entry) for entry in declared],
                    f"reports/{name}.json does not match the corrections declared beside "
                    f"it; rebuild it so the record a reader sees is the record the code "
                    f"keeps",
                )

    def test_a_correction_says_what_it_corrects_and_to_what(self):
        for name, declared, _ in self.SOURCES:
            for entry in declared:
                with self.subTest(report=name, figure=entry.get("figure")):
                    keys = set(entry)
                    self.assertTrue(
                        {"figure", "was", "now"} <= keys or {"figure", "corrected_to"} <= keys,
                        f"a superseded figure in {name} names no replacement: {entry}",
                    )
                    self.assertTrue(
                        {"why", "reason"} & keys,
                        f"a superseded figure in {name} gives no reason: {entry}",
                    )


class StatusPillsAreHonest(unittest.TestCase):
    """The defect found across this portfolio in December: a plan page still
    reading 'Awaiting your approval' for work that shipped."""

    def test_every_plan_has_two_pills_that_agree(self):
        for plan in plans():
            pills = pills_in(plan.read_text(encoding="utf-8"))
            self.assertEqual(len(pills), 2, f"{plan.name} should carry exactly two status pills")
            self.assertEqual(
                pills[0], pills[1], f"{plan.name}: the contents pill and the header pill differ"
            )

    def test_every_pill_uses_the_declared_vocabulary(self):
        for plan in plans():
            for pill in pills_in(plan.read_text(encoding="utf-8")):
                self.assertIn(pill, PILL_VOCABULARY, f"{plan.name}: unexpected pill {pill!r}")

    def test_a_pill_claiming_built_needs_the_audit_to_exist(self):
        for plan in plans():
            for pill in pills_in(plan.read_text(encoding="utf-8")):
                if "built" in pill.lower():
                    self.assertTrue(
                        audit.REPORT_PATH.exists(),
                        f"{plan.name} claims {pill!r} but there is no audit report",
                    )

    def test_the_header_and_footer_revisions_agree(self):
        for plan in plans():
            text = plan.read_text(encoding="utf-8")
            revisions = {int(number) for number in re.findall(r"[Rr]evision (\d+)", text)}
            self.assertEqual(
                len(revisions), 1, f"{plan.name} states more than one revision: {revisions}"
            )


class PendingPlansAreDeclared(unittest.TestCase):
    """Exempting a plan from the figure check has to be a deliberate act.

    A plan is exempt only while it is unbuilt. The moment its pill says it is
    built, its figures have to be reproducible from a committed report -- so
    the exemption cannot outlive the work the way a stale status pill did
    across this portfolio in December.
    """

    def test_a_pending_plan_is_not_claiming_to_be_built(self):
        for plan in plans():
            if plan.name in PENDING_PLANS:
                self.assertFalse(
                    claims_built(plan.read_text(encoding="utf-8")),
                    f"{plan.name} says it is built but is still exempt from the "
                    "figure check; remove it from PENDING_PLANS",
                )

    def test_a_built_plan_is_not_exempt(self):
        for plan in plans():
            if claims_built(plan.read_text(encoding="utf-8")):
                self.assertNotIn(plan.name, PENDING_PLANS, f"{plan.name}")

    def test_every_pending_plan_exists(self):
        names = {plan.name for plan in plans()}
        self.assertEqual(
            PENDING_PLANS - names, set(), "PENDING_PLANS names a plan that is not there"
        )

    def test_at_least_one_plan_is_actually_checked(self):
        checked = [p.name for p in plans() if p.name not in PENDING_PLANS]
        self.assertTrue(checked, "every plan is exempt; the figure check is doing nothing")


if __name__ == "__main__":
    unittest.main()
