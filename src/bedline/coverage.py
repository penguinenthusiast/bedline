"""Measure the feature table and write reports/feature-audit.json.

Every number Plan 02 states, and every number the README will state about M2,
is computed here and read back out of this file by tests/test_reported_figures.py.
The rule the portfolio keeps learning: numbers computed in code stay correct and
numbers typed into prose drift, so prose is checked against the file.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb

from bedline import features, snapshot, splits
from bedline.contract import (
    DEVICE_FLAGS,
    LAB_COVERAGE_THRESHOLD,
    LAB_FEATURES,
    VITAL_AGGREGATES,
    VITAL_FEATURES,
    utc_now_iso,
)

REPORT_PATH = snapshot.REPO_ROOT / "reports" / "feature-audit.json"

#: Figures that were published in an earlier revision of a plan and have since
#: been recomputed. Kept so the reported-figures test can tell a stale number
#: from an uncheckable one, and so the correction is on the record rather than
#: quietly overwritten. M1 keeps the same list for the same reason.
SUPERSEDED_FIGURES: tuple[dict[str, str], ...] = (
    {
        "figure": "35",
        "where": "Plan 02, D7: hospitals held out",
        "corrected_to": "36",
        "why": (
            "The plan quoted a probe that took hospitals until it reached 20% of the "
            "cohort and stopped at 35. The committed rule adds a whole hospital at a "
            "time until the share is reached, which takes one more."
        ),
    },
    {
        "figure": "20.1%",
        "where": "Plan 02, D7: share of the cohort held out",
        "corrected_to": "19.7%",
        "why": (
            "The probe did not yet remove the stays of patients seen at more than one "
            "hospital. Six such stays return to the training side, so the held-out "
            "share is 314 of 1,595 rather than 320."
        ),
    },
    {
        "figure": "778",
        "where": "Plan 02, D8 and the README: rows with no blank at all",
        "corrected_to": "777",
        "why": (
            "Found in M3, not in M2. REGR_SLOPE returns a float NaN rather than NULL when "
            "every reading of a signal carries the same offset, so the slope was undefined "
            "for five stays and the IS NULL count could not see it. sql/06_vitals.sql now "
            "writes both the one-reading case and the one-offset case as NULL, and the "
            "blank count moved by one row."
        ),
    },
)


def _rows(con: duckdb.DuckDBPyConnection, sql: str) -> list[dict[str, Any]]:
    cursor = con.execute(sql)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _one(con: duckdb.DuckDBPyConnection, sql: str) -> dict[str, Any]:
    found = _rows(con, sql)
    return found[0] if found else {}


def lab_coverage(con: duckdb.DuckDBPyConnection, cohort_stays: int) -> dict[str, Any]:
    """The evidence for D1: where the coverage curve falls away, and what that costs."""
    rows = _rows(
        con,
        "SELECT c.labname, c.stays, c.results, c.non_numeric, "
        "r.stays_with_two_or_more FROM lab_coverage c "
        "JOIN lab_repeatability r ON r.labname = c.labname ORDER BY c.stays DESC",
    )
    for row in rows:
        row["coverage"] = round(row["stays"] / cohort_stays, 4)
        row["repeatable"] = round(row["stays_with_two_or_more"] / cohort_stays, 4)

    thresholds = {}
    for cut in (90, 80, 70, 60, 50):
        thresholds[f"clearing_{cut}_percent"] = sum(
            1 for row in rows if row["coverage"] >= cut / 100
        )

    chosen = {row["labname"] for row in rows if row["coverage"] >= LAB_COVERAGE_THRESHOLD}
    return {
        "distinct_labnames_in_window": len(rows),
        "threshold": LAB_COVERAGE_THRESHOLD,
        "names_clearing_threshold": sorted(chosen),
        "count_clearing_threshold": len(chosen),
        "coverage_curve": thresholds,
        "selected": [row for row in rows if row["labname"] in chosen],
        "best_excluded": [row for row in rows if row["labname"] not in chosen][:5],
    }


def cell_shape(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """The measurement that overturned Plan 01's sketch of this table."""
    shape = _one(con, "SELECT * FROM lab_cell_shape")
    pairs = shape["pairs"]
    chosen = ", ".join("'" + name.replace("'", "''") + "'" for name in LAB_FEATURES)
    selected = _one(
        con,
        "SELECT COUNT(*) AS pairs, COUNT(*) FILTER (WHERE results = 1) AS single_result FROM ("
        f"SELECT stay_id, labname, COUNT(*) AS results FROM lab_window "
        f"WHERE value IS NOT NULL AND labname IN ({chosen}) GROUP BY stay_id, labname)",
    )
    return {
        "stay_and_test_pairs": pairs,
        "pairs_with_one_result": shape["single_result"],
        "pairs_with_two_or_more": shape["two_or_more"],
        "pairs_with_three_or_more": shape["three_or_more"],
        "share_with_one_result": round(100 * shape["single_result"] / pairs, 1),
        "share_with_three_or_more": round(100 * shape["three_or_more"] / pairs, 1),
        "selected_tests_only": {
            "stay_and_test_pairs": selected["pairs"],
            "pairs_with_one_result": selected["single_result"],
            "share_with_one_result": round(100 * selected["single_result"] / selected["pairs"], 1),
        },
    }


def vital_coverage(con: duckdb.DuckDBPyConnection, cohort_stays: int) -> dict[str, Any]:
    rows = _rows(con, "SELECT * FROM vital_coverage")
    for row in rows:
        row["coverage"] = round(row["stays"] / cohort_stays, 4)
        row["repeatable"] = round(row["stays_with_two_or_more"] / cohort_stays, 4)
        row["median_readings_per_stay"] = float(row["median_readings_per_stay"])
    heartrate = next(row for row in rows if row["signal"] == "heartrate")
    spread = _one(
        con,
        "SELECT MIN(readings) AS min_readings, MEDIAN(readings) AS median_readings, "
        "QUANTILE_CONT(readings, 0.9) AS p90_readings, MAX(readings) AS max_readings FROM ("
        "SELECT stay_id, COUNT(*) AS readings FROM vital_window "
        "WHERE signal = 'heartrate' GROUP BY stay_id)",
    )
    return {
        "signals": rows,
        "aggregated": list(VITAL_FEATURES),
        "aggregates_each": list(VITAL_AGGREGATES),
        "heartrate_readings_per_stay": {k: float(v) for k, v in spread.items()},
        "heartrate_coverage": heartrate["coverage"],
        "rows_in_window": _one(con, "SELECT COUNT(*) AS n FROM vital_window")["n"],
    }


def device_flags(con: duckdb.DuckDBPyConnection, cohort_stays: int) -> list[dict[str, Any]]:
    out = []
    for column, signals in DEVICE_FLAGS.items():
        stays = con.execute(f"SELECT COUNT(*) FROM feature_table WHERE {column}").fetchone()[0]
        out.append(
            {
                "column": column,
                "signals": list(signals),
                "stays": stays,
                "share": round(100 * stays / cohort_stays, 1),
            }
        )
    return out


def missingness(con: duckdb.DuckDBPyConnection, columns: list[str], rows: int) -> dict[str, Any]:
    """What is blank, and where. D8 fills none of it; M3 fills it inside a fold."""
    blanks = []
    for column in columns:
        missing = con.execute(
            f'SELECT COUNT(*) FROM feature_table WHERE "{column}" IS NULL'
        ).fetchone()[0]
        if missing:
            blanks.append(
                {"column": column, "missing": missing, "share": round(100 * missing / rows, 1)}
            )
    blanks.sort(key=lambda item: -item["missing"])
    complete = _one(
        con,
        "SELECT COUNT(*) AS n FROM feature_table WHERE "
        + " AND ".join(f'"{c}" IS NOT NULL' for c in columns),
    )["n"]
    return {
        "columns_with_blanks": len(blanks),
        "columns_complete": len(columns) - len(blanks),
        "rows_with_no_blank_at_all": complete,
        "worst": blanks[:8],
        "best": blanks[-5:],
    }


def pre_admission(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """D6. Measured, reported, and deliberately not used by any feature."""
    row = _one(con, "SELECT * FROM pre_admission_sensitivity")
    every = _one(
        con,
        "SELECT COUNT(*) AS rows, COUNT(DISTINCT stay_id) AS stays FROM ("
        "SELECT c.stay_id FROM read_csv(getvariable('lab'), header = true, all_varchar = true) l "
        "JOIN cohort c ON c.stay_id = CAST(l.patientunitstayid AS VARCHAR) "
        "WHERE TRY_CAST(l.labresultoffset AS BIGINT) < 0)",
    )
    rows_before = row["rows_before_unit_admission"]
    within = row["rows_within_this_hospital_stay"]
    return {
        "rows_before_unit_admission": rows_before,
        "stays_with_pre_admission_results": every["stays"],
        "rows_within_this_hospital_stay": within,
        "rows_predating_this_hospital_stay": rows_before - within,
        "share_predating_this_hospital_stay": round(100 * (rows_before - within) / rows_before, 1),
        "stays_affected_if_admitted": row["stays_affected"],
        "earliest_offset_minutes": row["earliest_offset"],
        "earliest_offset_days": round(abs(row["earliest_offset"]) / 1440, 1),
        "used_by_any_feature": False,
    }


def build_report() -> dict[str, Any]:
    con = features.connect()
    shape = features.build(con)
    features.write(con)

    stays = splits.read_cohort(con)
    splits.write(splits.assign(stays))
    fold_report = splits.check(splits.read(), expected_stays=len(stays))

    cohort_stays = shape["rows"]
    columns = shape["column_names"]
    window = _one(con, "SELECT * FROM window_bounds")

    return {
        "generated_utc": utc_now_iso(),
        "snapshot_id": snapshot.SNAPSHOT_ID,
        "milestone": "M2",
        "fits_anything": False,
        "window": {
            "start_minute": window["window_start_minute"],
            "end_minute": window["window_end_minute"],
            "earliest_lab_used": window["earliest_lab_used"],
            "latest_lab_used": window["latest_lab_used"],
            "lab_results_in_window": _one(con, "SELECT COUNT(*) AS n FROM lab_window")["n"],
            # Rows of the monitor feed, as the source stores them: one row can
            # carry several signals. vital_coverage counts the values instead,
            # which is the larger number and a different thing.
            "vital_rows_in_window": _one(
                con,
                "SELECT COUNT(*) AS n FROM read_csv(getvariable('vitals'), header = true, "
                "all_varchar = true) v JOIN cohort c "
                "ON c.stay_id = CAST(v.patientunitstayid AS VARCHAR) "
                "WHERE TRY_CAST(v.observationoffset AS BIGINT) BETWEEN 0 AND 1440",
            )["n"],
        },
        "feature_table": {
            "rows": shape["rows"],
            "columns": shape["columns"],
            "blocks": shape["blocks"],
            "carries_label": False,
            "spot_check": shape["spot_check"],
        },
        "lab_coverage": lab_coverage(con, cohort_stays),
        "cell_shape": cell_shape(con),
        "vital_coverage": vital_coverage(con, cohort_stays),
        "device_flags": device_flags(con, cohort_stays),
        "missingness": missingness(con, columns, cohort_stays),
        "splits": fold_report,
        "pre_admission_sensitivity": pre_admission(con),
        "superseded_figures": list(SUPERSEDED_FIGURES),
    }


def write_report(report: dict[str, Any] | None = None, path: Path = REPORT_PATH) -> Path:
    report = report or build_report()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def load_report(path: Path = REPORT_PATH) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(
            f"no feature audit at {path}. Run `uv run bedline features` to build it."
        )
    return json.loads(path.read_text(encoding="utf-8"))
