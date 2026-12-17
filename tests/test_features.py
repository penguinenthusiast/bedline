"""The feature table is the shape the contract says, and its columns agree.

Plan 02, decision D9: no second implementation of seventy aggregates. These
tests assert properties that must hold whatever the data says, check the two
copies of the laboratory list against each other, and recompute a seeded sample
of cells in plain Python.
"""

from __future__ import annotations

import unittest

import duckdb

from bedline import features
from bedline.contract import (
    ADMISSION_FEATURES,
    DEVICE_FLAGS,
    INTENSITY_FEATURES,
    LAB_FEATURES,
    LABEL_COLUMN,
    VITAL_AGGREGATES,
    VITAL_FEATURES,
    FeatureError,
    _slug,
    assert_feature_table_shape,
    assert_no_label_column,
    feature_columns,
)
from tests.support import requires_snapshot


class TheContractDescribesTheTable(unittest.TestCase):
    """These need no snapshot: they are statements about the contract itself."""

    def test_every_block_is_accounted_for(self) -> None:
        columns = feature_columns()
        expected = (
            1
            + len(ADMISSION_FEATURES)
            + 2 * len(LAB_FEATURES)
            + len(VITAL_AGGREGATES) * len(VITAL_FEATURES)
            + len(DEVICE_FLAGS)
            + len(INTENSITY_FEATURES)
        )
        self.assertEqual(len(columns), expected)
        self.assertEqual(len(set(columns)), len(columns), "a column name is repeated")

    def test_the_label_is_not_a_feature(self) -> None:
        self.assertNotIn(LABEL_COLUMN, feature_columns())
        assert_no_label_column(feature_columns())

    def test_a_table_carrying_the_label_is_refused(self) -> None:
        with self.assertRaises(FeatureError) as caught:
            assert_no_label_column([*feature_columns(), LABEL_COLUMN])
        self.assertIn(LABEL_COLUMN, str(caught.exception))

    def test_a_discharge_time_column_is_refused(self) -> None:
        from bedline.contract import BoundaryError

        with self.assertRaises(BoundaryError):
            assert_feature_table_shape(
                [*feature_columns(), "unitdischargeoffset"], 1595, expected_rows=1595
            )

    def test_a_missing_column_is_refused(self) -> None:
        with self.assertRaises(FeatureError) as caught:
            assert_feature_table_shape(list(feature_columns())[:-1], 1595, expected_rows=1595)
        self.assertIn("72 columns", str(caught.exception))

    def test_the_wrong_number_of_rows_is_refused(self) -> None:
        with self.assertRaises(FeatureError) as caught:
            assert_feature_table_shape(list(feature_columns()), 1594, expected_rows=1595)
        self.assertIn("1594", str(caught.exception))

    def test_lab_names_become_usable_column_suffixes(self) -> None:
        for name in LAB_FEATURES:
            slug = _slug(name)
            self.assertTrue(slug)
            self.assertTrue(slug[0].isalpha(), f"{name!r} slugs to {slug!r}")
            self.assertTrue(all(c.isalnum() or c == "_" for c in slug))
        self.assertEqual(len({_slug(name) for name in LAB_FEATURES}), len(LAB_FEATURES))


class TheBuiltTableMatches(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.con: duckdb.DuckDBPyConnection | None = None

    def connection(self) -> duckdb.DuckDBPyConnection:
        if TheBuiltTableMatches.con is None:
            TheBuiltTableMatches.con = features.connect()
        return TheBuiltTableMatches.con

    @requires_snapshot
    def test_one_row_per_eligible_stay(self) -> None:
        con = self.connection()
        rows = con.execute("SELECT COUNT(*) FROM feature_table").fetchone()[0]
        cohort = con.execute("SELECT COUNT(*) FROM cohort").fetchone()[0]
        distinct = con.execute(
            "SELECT COUNT(DISTINCT patientunitstayid) FROM feature_table"
        ).fetchone()[0]
        self.assertEqual(rows, cohort)
        self.assertEqual(rows, distinct)

    @requires_snapshot
    def test_columns_are_exactly_the_contract(self) -> None:
        con = self.connection()
        self.assertEqual(tuple(features.columns_of(con, "feature_table")), feature_columns())

    @requires_snapshot
    def test_the_two_copies_of_the_lab_list_agree(self) -> None:
        features.assert_lab_list_agrees(self.connection())

    @requires_snapshot
    def test_a_lab_list_that_drifts_is_caught(self) -> None:
        """Mutate one copy and prove the check notices."""
        con = duckdb.connect()
        con.execute(
            "CREATE OR REPLACE TEMP VIEW lab_features AS "
            "SELECT 1 AS stay_id, 1 AS last_sodium, true AS measured_sodium"
        )
        with self.assertRaises(FeatureError) as caught:
            features.assert_lab_list_agrees(con)
        self.assertIn("disagree", str(caught.exception))

    @requires_snapshot
    def test_properties_hold(self) -> None:
        features.assert_properties(self.connection())

    @requires_snapshot
    def test_a_flag_that_disagrees_with_its_value_is_caught(self) -> None:
        con = self.connection()
        con.execute("CREATE OR REPLACE TEMP TABLE honest AS SELECT * FROM feature_table")
        con.execute(
            "CREATE OR REPLACE TEMP VIEW feature_table AS "
            "SELECT * REPLACE (NOT measured_sodium AS measured_sodium) FROM honest"
        )
        try:
            with self.assertRaises(FeatureError) as caught:
                features.assert_properties(con)
            self.assertIn("measured_sodium", str(caught.exception))
        finally:
            TheBuiltTableMatches.con = None

    @requires_snapshot
    def test_sampled_cells_recomputed_in_python_agree(self) -> None:
        checked = features.spot_check_cells(self.connection())
        self.assertEqual(len(checked), features.SPOT_CHECK_CELLS)
        self.assertTrue(all(cell["readings"] > 0 for cell in checked))

    @requires_snapshot
    def test_an_aggregate_over_the_whole_stay_is_caught_by_the_spot_check(self) -> None:
        """Rung 2, from the other side: widen one aggregate past the window and
        show that the Python recomputation refuses the result."""
        con = features.connect()
        con.execute("CREATE OR REPLACE TEMP TABLE honest AS SELECT * FROM feature_table")
        con.execute(
            """
            CREATE OR REPLACE TEMP VIEW feature_table AS
            SELECT f.* REPLACE (w.whole_stay AS count_heartrate)
            FROM honest f
            JOIN (
                SELECT CAST(v.patientunitstayid AS VARCHAR) AS stay_id,
                       COUNT(*) AS whole_stay
                FROM read_csv(getvariable('vitals'), header = true, all_varchar = true) v
                WHERE NULLIF(TRIM(v.heartrate), '') IS NOT NULL
                GROUP BY 1
            ) w ON w.stay_id = CAST(f.patientunitstayid AS VARCHAR)
            """
        )
        with self.assertRaises(FeatureError) as caught:
            features.spot_check_cells(con)
        self.assertIn("count_heartrate", str(caught.exception))

    @requires_snapshot
    def test_every_chosen_lab_clears_the_threshold_on_this_snapshot(self) -> None:
        """D1 is a decision about this snapshot. If a refresh moves coverage, the
        list has to be decided again rather than drifting quietly."""
        from bedline.contract import LAB_COVERAGE_THRESHOLD

        con = self.connection()
        cohort = con.execute("SELECT COUNT(*) FROM cohort").fetchone()[0]
        rows = con.execute(
            "SELECT labname, stays FROM lab_coverage WHERE labname IN "
            "(" + ", ".join("'" + n.replace("'", "''") + "'" for n in LAB_FEATURES) + ")"
        ).fetchall()
        self.assertEqual(len(rows), len(LAB_FEATURES), "a chosen test is missing from the data")
        for name, stays in rows:
            self.assertGreaterEqual(
                stays / cohort, LAB_COVERAGE_THRESHOLD, f"{name} no longer clears the threshold"
            )

    @requires_snapshot
    def test_nothing_outside_the_chosen_set_clears_it(self) -> None:
        from bedline.contract import LAB_COVERAGE_THRESHOLD

        con = self.connection()
        cohort = con.execute("SELECT COUNT(*) FROM cohort").fetchone()[0]
        extra = con.execute(
            "SELECT labname FROM lab_coverage WHERE stays >= ? AND labname NOT IN "
            "(" + ", ".join("'" + n.replace("'", "''") + "'" for n in LAB_FEATURES) + ")",
            [LAB_COVERAGE_THRESHOLD * cohort],
        ).fetchall()
        self.assertEqual([name for (name,) in extra], [], "a test clears D1 but has no column")

    @requires_snapshot
    def test_intensity_counts_match_the_window(self) -> None:
        con = self.connection()
        mismatch = con.execute(
            "SELECT COUNT(*) FROM feature_table f LEFT JOIN "
            "(SELECT stay_id, COUNT(*) AS n FROM lab_window GROUP BY 1) l "
            "ON l.stay_id = CAST(f.patientunitstayid AS VARCHAR) "
            "WHERE f.lab_results_in_window <> COALESCE(l.n, 0)"
        ).fetchone()[0]
        self.assertEqual(mismatch, 0)


if __name__ == "__main__":
    unittest.main()
