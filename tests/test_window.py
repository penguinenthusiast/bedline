"""Boundary rungs 1 to 4: nothing from after minute 1,440 may reach a feature.

These are the tests Plan 02 promised would fail on bad input. Each builds a
small table by hand, runs the real check against it, and asserts the refusal --
the pattern M1 used for the gates, and for the same reason: an assertion that
has never fired is not known to work.
"""

from __future__ import annotations

import unittest

import duckdb

from bedline.contract import (
    MINUTES_PER_DAY,
    PREDICTION_MINUTE,
    BoundaryError,
    FeatureError,
    LeakageError,
    assert_fitted_inside_fold,
    assert_measurement_in_window,
)
from bedline.features import assert_window_is_respected
from tests.support import requires_snapshot


def _window_tables(con: duckdb.DuckDBPyConnection, lab_offsets, vital_offsets) -> None:
    """Stand in for the real window views with hand-written rows."""
    con.execute("CREATE OR REPLACE TEMP TABLE lab_window (stay_id VARCHAR, offset_minutes BIGINT)")
    con.execute(
        "CREATE OR REPLACE TEMP TABLE vital_window (stay_id VARCHAR, offset_minutes BIGINT)"
    )
    for offset in lab_offsets:
        con.execute("INSERT INTO lab_window VALUES ('1', ?)", [offset])
    for offset in vital_offsets:
        con.execute("INSERT INTO vital_window VALUES ('1', ?)", [offset])


class WindowIsClosedAtBothEnds(unittest.TestCase):
    """Rung 1. The window is the closed interval [0, 1440]."""

    def setUp(self) -> None:
        self.con = duckdb.connect()

    def test_the_minute_of_prediction_is_inside(self) -> None:
        _window_tables(self.con, [0, 720, PREDICTION_MINUTE], [0, PREDICTION_MINUTE])
        assert_window_is_respected(self.con)

    def test_one_minute_late_is_refused(self) -> None:
        _window_tables(self.con, [0, PREDICTION_MINUTE + 1], [0])
        with self.assertRaises(BoundaryError) as caught:
            assert_window_is_respected(self.con)
        self.assertIn("1441", str(caught.exception))
        self.assertIn("[0, 1440]", str(caught.exception))

    def test_before_admission_is_refused(self) -> None:
        _window_tables(self.con, [-1, 10], [0])
        with self.assertRaises(BoundaryError):
            assert_window_is_respected(self.con)

    def test_a_vital_from_day_three_is_refused(self) -> None:
        _window_tables(self.con, [0], [0, 3 * MINUTES_PER_DAY])
        with self.assertRaises(BoundaryError) as caught:
            assert_window_is_respected(self.con)
        self.assertIn("vital_window", str(caught.exception))

    def test_an_empty_window_is_refused_rather_than_reported_as_clean(self) -> None:
        _window_tables(self.con, [], [])
        with self.assertRaises(FeatureError) as caught:
            assert_window_is_respected(self.con)
        self.assertIn("empty", str(caught.exception))


class AggregatesReadOnlyTheWindow(unittest.TestCase):
    """Rungs 2 and 3, on real data: the SQL is asked what it actually read."""

    @requires_snapshot
    def test_no_aggregate_sees_past_the_prediction_minute(self) -> None:
        from bedline.features import connect

        con = connect()
        assert_window_is_respected(con)
        for view in ("lab_window", "vital_window"):
            low, high = con.execute(
                f"SELECT MIN(offset_minutes), MAX(offset_minutes) FROM {view}"
            ).fetchone()
            self.assertGreaterEqual(low, 0, f"{view} reaches before admission")
            self.assertLessEqual(high, PREDICTION_MINUTE, f"{view} reaches past the window")

    @requires_snapshot
    def test_last_value_is_the_last_in_the_window_not_the_last_in_the_stay(self) -> None:
        """Rung 3. The two differ for most stays; if they did not, the test would
        pass whatever the code did, so the test first proves they differ."""
        from bedline.features import connect

        con = connect()
        differs = con.execute(
            """
            SELECT COUNT(*) FROM (
                SELECT w.stay_id, w.labname,
                       MAX(w.offset_minutes) AS last_in_window,
                       MAX(a.offset_minutes) AS last_in_stay
                FROM lab_window w
                JOIN (
                    SELECT CAST(patientunitstayid AS VARCHAR) AS stay_id,
                           TRIM(labname) AS labname,
                           TRY_CAST(labresultoffset AS BIGINT) AS offset_minutes
                    FROM read_csv(getvariable('lab'), header = true, all_varchar = true)
                ) a ON a.stay_id = w.stay_id AND a.labname = w.labname
                GROUP BY w.stay_id, w.labname
                HAVING MAX(a.offset_minutes) > MAX(w.offset_minutes)
            )
            """
        ).fetchone()[0]
        self.assertGreater(
            differs, 0, "the two definitions agree everywhere, so this test proves nothing"
        )
        beyond = con.execute(
            "SELECT COUNT(*) FROM lab_window WHERE offset_minutes > ?", [PREDICTION_MINUTE]
        ).fetchone()[0]
        self.assertEqual(beyond, 0)

    @requires_snapshot
    def test_a_device_flag_counts_only_the_first_day(self) -> None:
        """Rung 4. A line inserted on day three must not raise the flag."""
        from bedline.features import connect

        con = connect()
        late = con.execute(
            """
            SELECT c.stay_id
            FROM cohort c
            JOIN read_csv(getvariable('vitals'), header = true, all_varchar = true) v
                 ON CAST(v.patientunitstayid AS VARCHAR) = c.stay_id
            WHERE NULLIF(TRIM(v.cvp), '') IS NOT NULL
            GROUP BY c.stay_id
            HAVING COUNT(*) FILTER (WHERE TRY_CAST(v.observationoffset AS BIGINT) > 1440) > 0
               AND COUNT(*) FILTER (
                       WHERE TRY_CAST(v.observationoffset AS BIGINT) BETWEEN 0 AND 1440) = 0
            """
        ).fetchall()
        self.assertGreater(
            len(late), 0, "no stay has a late-only central line, so this test proves nothing"
        )
        raised = con.execute(
            "SELECT COUNT(*) FROM feature_table WHERE has_central_line "
            "AND CAST(patientunitstayid AS VARCHAR) IN (" + ", ".join("?" for _ in late) + ")",
            [stay for (stay,) in late],
        ).fetchone()[0]
        self.assertEqual(raised, 0, "a central line first charted after the window raised the flag")


class FittedStepsStayInsideTheFold(unittest.TestCase):
    """Rung 5. M2 fits nothing, so this is the assertion M3 will call."""

    def test_fitting_on_the_whole_cohort_is_refused(self) -> None:
        with self.assertRaises(LeakageError) as caught:
            assert_fitted_inside_fold(fitted_on_rows=1595, training_fold_rows=1276)
        self.assertIn("1595", str(caught.exception))
        self.assertIn("1276", str(caught.exception))

    def test_fitting_on_the_training_fold_is_allowed(self) -> None:
        assert_fitted_inside_fold(fitted_on_rows=1276, training_fold_rows=1276)


class ContractLevelWindowCheck(unittest.TestCase):
    """The M1 assertion, exercised on the offsets M2 actually uses."""

    def test_measurement_at_the_boundary_is_accepted(self) -> None:
        assert_measurement_in_window(0, feature="last_sodium", stay_id="1")
        assert_measurement_in_window(PREDICTION_MINUTE, feature="last_sodium", stay_id="1")

    def test_measurement_past_the_boundary_is_refused(self) -> None:
        with self.assertRaises(BoundaryError):
            assert_measurement_in_window(PREDICTION_MINUTE + 1, feature="last_sodium", stay_id="1")


if __name__ == "__main__":
    unittest.main()
