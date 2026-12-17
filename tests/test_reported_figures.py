"""Numbers typed into prose must still match the data that produced them.

This is the lesson the four finished projects in this portfolio each learned
the hard way: figures computed in code stayed correct, figures typed into
README files and case studies drifted away from them. Bedline starts with the
check rather than retrofitting it.

reports/cohort-audit.json is the single source for every quantity. Two checks
run in opposite directions:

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

from bedline import audit

REPO_ROOT = audit.REPO_ROOT
README = REPO_ROOT / "README.md"
PLANS_DIR = REPO_ROOT / "docs" / "plans"

#: Plans whose figures are measurements taken while the plan was being written,
#: not results a committed report reproduces. A plan may sit here only while it
#: is unbuilt; `PendingPlansAreDeclared` below makes this list and the status
#: pills agree, so a plan cannot be marked built while its figures go unchecked,
#: and cannot be quietly exempted while claiming to be finished.
PENDING_PLANS = {"plan-02-feature-table.html"}

#: Pills a plan is allowed to wear, newest state last.
PILL_VOCABULARY = (
    "Awaiting your approval",
    "Approved · M1 in progress",
    "M1 built · cohort audited",
)

#: Numbers that are allowed in prose without being audit figures: calendar
#: years, and the contract constants that are decisions rather than findings.
ALLOWED_NON_FIGURES = {1440, 2014, 2015, 2026, 2027}

#: (dotted path into the report, format spec, documents that must carry it)
PUBLISHED: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("source_rows.unit_stays", "{:,}", ("readme", "plan")),
    ("cohort.stays", "{:,}", ("readme", "plan")),
    ("cohort.patients", "{:,}", ("readme", "plan")),
    ("cohort.hospital_stays", "{:,}", ("plan",)),
    ("cohort.hospitals", "{:,}", ("plan",)),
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
)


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

    def test_the_report_is_valid_json_and_names_its_milestone(self):
        report = json.loads(audit.REPORT_PATH.read_text(encoding="utf-8"))
        self.assertEqual(report["milestone"], "M1")
        self.assertTrue(report["fits_nothing"])


class PublishedFiguresAppearInProse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = audit.load_report()
        cls.documents = {"readme": README.read_text(encoding="utf-8")}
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


class ProseCarriesNoFigureTheAuditLacks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.known = collect_report_numbers(audit.load_report(), set()) | ALLOWED_NON_FIGURES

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

    def test_every_plan(self):
        for plan in plans():
            if plan.name in PENDING_PLANS:
                continue
            text = strip_markup(plan.read_text(encoding="utf-8"))
            unknown = sorted(self._grouped_numbers(text) - self.known)
            self.assertEqual(
                unknown, [], f"{plan.name} quotes figures the audit does not hold: {unknown}"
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
