"""The folds partition the cohort, and no patient crosses one.

Plan 02, decision D7. M1 wrote assert_no_patient_overlap and tested it on
invented data; here it runs against the folds the project will actually report
from. 198 of the 1,311 patients have more than one stay, so this is not a
theoretical risk: a naive split would leak on roughly one patient in seven.
"""

from __future__ import annotations

import csv
import unittest
from collections import Counter, defaultdict

from bedline import splits
from bedline.contract import FOLD_SEED, N_FOLDS, CohortError, LeakageError
from tests.support import requires_snapshot


def _stays(spec: list[tuple[str, str, str]]) -> list[splits.Stay]:
    return [splits.Stay(stay, patient, hospital) for stay, patient, hospital in spec]


class FoldsAreDrawnWithoutLookingAtTheLabel(unittest.TestCase):
    """Invented cohorts, so these run without the snapshot."""

    def test_a_patient_lands_in_exactly_one_fold(self) -> None:
        stays = _stays([(str(i), f"p{i // 3}", f"h{i % 4}") for i in range(60)])
        folds = splits.patient_folds(stays)
        self.assertEqual(len(folds), len({stay.patient for stay in stays}))
        self.assertEqual(sorted(set(folds.values())), list(range(N_FOLDS)))

    def test_the_same_seed_draws_the_same_folds(self) -> None:
        stays = _stays([(str(i), f"p{i // 2}", "h1") for i in range(40)])
        self.assertEqual(splits.patient_folds(stays), splits.patient_folds(stays))

    def test_a_different_seed_draws_different_folds(self) -> None:
        stays = _stays([(str(i), f"p{i}", "h1") for i in range(40)])
        self.assertNotEqual(
            splits.patient_folds(stays, seed=FOLD_SEED),
            splits.patient_folds(stays, seed=FOLD_SEED + 1),
        )

    def test_folds_stay_even_when_one_patient_has_many_stays(self) -> None:
        heavy = [("h" + str(i), "busy", "h1") for i in range(20)]
        rest = [(str(i), f"p{i}", "h1") for i in range(80)]
        stays = _stays(heavy + rest)
        rows = splits.assign(stays)
        sizes = Counter(row["fold"] for row in rows)
        self.assertLessEqual(max(sizes.values()) - min(sizes.values()), 20)

    def test_a_straddling_patient_never_lands_on_the_held_out_side(self) -> None:
        stays = _stays(
            [("1", "wanderer", "h0"), ("2", "wanderer", "h1")]
            + [(str(i + 10), f"p{i}", f"h{i % 6}") for i in range(60)]
        )
        rows = splits.assign(stays)
        wanderer = [row for row in rows if row["uniquepid"] == "wanderer"]
        self.assertTrue(all(not row["hospital_heldout"] for row in wanderer))


class TheCheckRefusesABrokenSplit(unittest.TestCase):
    def test_a_patient_in_two_folds_is_refused(self) -> None:
        rows = [
            {
                "patientunitstayid": "1",
                "uniquepid": "p1",
                "hospitalid": "h1",
                "fold": 0,
                "hospital_heldout": "false",
            },
            {
                "patientunitstayid": "2",
                "uniquepid": "p1",
                "hospitalid": "h1",
                "fold": 1,
                "hospital_heldout": "false",
            },
        ] + [
            {
                "patientunitstayid": str(i + 10),
                "uniquepid": f"q{i}",
                "hospitalid": "h1",
                "fold": i % N_FOLDS,
                "hospital_heldout": "false",
            }
            for i in range(10)
        ]
        with self.assertRaises(LeakageError) as caught:
            splits.check(rows, expected_stays=len(rows))
        self.assertIn("p1", str(caught.exception))

    def test_a_repeated_stay_is_refused(self) -> None:
        rows = [
            {
                "patientunitstayid": "1",
                "uniquepid": "p1",
                "hospitalid": "h1",
                "fold": 0,
                "hospital_heldout": "false",
            },
            {
                "patientunitstayid": "1",
                "uniquepid": "p2",
                "hospitalid": "h1",
                "fold": 1,
                "hospital_heldout": "false",
            },
        ]
        with self.assertRaises(CohortError) as caught:
            splits.check(rows, expected_stays=2)
        self.assertIn("more than once", str(caught.exception))

    def test_a_short_fold_file_is_refused(self) -> None:
        rows = [
            {
                "patientunitstayid": str(i),
                "uniquepid": f"p{i}",
                "hospitalid": "h1",
                "fold": i % N_FOLDS,
                "hospital_heldout": "false",
            }
            for i in range(10)
        ]
        with self.assertRaises(CohortError) as caught:
            splits.check(rows, expected_stays=1595)
        self.assertIn("1595", str(caught.exception))

    def test_a_missing_fold_file_names_the_command_that_writes_it(self) -> None:
        from pathlib import Path

        with self.assertRaises(CohortError) as caught:
            splits.read(Path("/nonexistent/folds.csv"))
        self.assertIn("bedline features", str(caught.exception))


class TheWrittenFoldsHold(unittest.TestCase):
    """Against the committed file, which is what M3 will read."""

    @requires_snapshot
    def test_the_file_covers_the_cohort_exactly(self) -> None:
        from bedline import features

        con = features.connect()
        cohort = {str(row[0]) for row in con.execute("SELECT stay_id FROM cohort").fetchall()}
        rows = splits.read()
        self.assertEqual({row["patientunitstayid"] for row in rows}, cohort)

    def test_no_patient_crosses_a_fold(self) -> None:
        if not splits.FOLDS_PATH.exists():
            self.skipTest("no fold file; run `uv run bedline features`")
        rows = splits.read()
        folds: dict[str, set[int]] = defaultdict(set)
        for row in rows:
            folds[row["uniquepid"]].add(int(row["fold"]))
        crossing = {p: sorted(f) for p, f in folds.items() if len(f) > 1}
        self.assertEqual(crossing, {}, "a patient appears in more than one fold")

    def test_repeat_patients_make_this_check_worth_running(self) -> None:
        if not splits.FOLDS_PATH.exists():
            self.skipTest("no fold file; run `uv run bedline features`")
        rows = splits.read()
        stays_per_patient = Counter(row["uniquepid"] for row in rows)
        repeats = sum(1 for count in stays_per_patient.values() if count > 1)
        self.assertGreater(
            repeats, 100, "too few repeat patients for the fold check to mean anything"
        )

    def test_the_committed_file_has_the_columns_m3_will_read(self) -> None:
        if not splits.FOLDS_PATH.exists():
            self.skipTest("no fold file; run `uv run bedline features`")
        with splits.FOLDS_PATH.open(newline="", encoding="utf-8") as handle:
            header = next(csv.reader(handle))
        self.assertEqual(tuple(header), splits.FIELDNAMES)

    def test_the_held_out_hospitals_share_no_patient_with_the_rest(self) -> None:
        if not splits.FOLDS_PATH.exists():
            self.skipTest("no fold file; run `uv run bedline features`")
        rows = splits.read()
        held = {row["uniquepid"] for row in rows if row["hospital_heldout"] == "true"}
        rest = {row["uniquepid"] for row in rows if row["hospital_heldout"] != "true"}
        self.assertEqual(held & rest, set())
        self.assertGreater(len(held), 0)


if __name__ == "__main__":
    unittest.main()
