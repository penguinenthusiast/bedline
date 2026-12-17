"""Build the feature table, the label table and the coverage report.

Milestone 2. Still fits nothing: every column here is a count, an extreme, an
average or a least-squares slope over measurements that already existed at
minute 1,440. Filling a blank or scaling a column would be a fitted step, and
fitted steps belong inside a training fold in M3 -- see D8 in Plan 02.

The SQL does the work. This module runs it in the right order, refuses the
result if it is not the shape the contract describes, and writes it out.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import duckdb

from bedline import snapshot
from bedline.contract import (
    DEVICE_FLAGS,
    LAB_FEATURES,
    VITAL_FEATURES,
    WINDOW_END_MINUTE,
    WINDOW_START_MINUTE,
    BoundaryError,
    FeatureError,
    assert_feature_table_shape,
    feature_columns,
)

REPO_ROOT = snapshot.REPO_ROOT
SQL_DIR = REPO_ROOT / "sql"
FEATURE_DIR = REPO_ROOT / "data" / "features"
FEATURES_PATH = FEATURE_DIR / "features.parquet"
LABELS_PATH = FEATURE_DIR / "labels.parquet"

#: Run in this order. Each file builds only on views the ones before it defined.
SQL_FILES: tuple[str, ...] = (
    "01_gates.sql",
    "02_cohort.sql",
    "04_window.sql",
    "05_labs.sql",
    "06_vitals.sql",
    "07_features.sql",
)

#: How many cells the spot check recomputes in plain Python (D9), and the seed
#: that makes the sample reproducible.
SPOT_CHECK_CELLS = 30
SPOT_CHECK_SEED = 11


def connect() -> duckdb.DuckDBPyConnection:
    """Open DuckDB with the snapshot paths bound and every view defined."""
    snapshot.verify()
    con = duckdb.connect()
    for variable, table in (("patient", "patient"), ("lab", "lab"), ("vitals", "vitalPeriodic")):
        con.execute(f"SET VARIABLE {variable} = ?", [str(snapshot.table_path(table))])
    for name in SQL_FILES:
        con.execute((SQL_DIR / name).read_text(encoding="utf-8"))
    return con


def columns_of(con: duckdb.DuckDBPyConnection, view: str) -> list[str]:
    return [column[0] for column in con.execute(f"SELECT * FROM {view} LIMIT 0").description]


def assert_window_is_respected(con: duckdb.DuckDBPyConnection) -> None:
    """Rung 1: nothing outside [0, 1440] may reach an aggregate.

    Asked of the views the features are actually built from, not of the raw
    table, because the claim under test is that those views are the only door.
    """
    for view, column in (("lab_window", "offset_minutes"), ("vital_window", "offset_minutes")):
        low, high = con.execute(f"SELECT MIN({column}), MAX({column}) FROM {view}").fetchone()
        if low is None:
            raise FeatureError(f"{view} is empty; the window cut removed everything")
        if low < WINDOW_START_MINUTE or high > WINDOW_END_MINUTE:
            raise BoundaryError(
                f"{view} carries offsets from {low} to {high}; the window is the closed "
                f"interval [{WINDOW_START_MINUTE}, {WINDOW_END_MINUTE}]"
            )


def assert_lab_list_agrees(con: duckdb.DuckDBPyConnection) -> None:
    """The 18 tests are named in the contract and again in the SQL (D1).

    Two copies of a list cannot drift apart quietly; one copy can.
    """
    in_sql = {
        name[len("last_") :] for name in columns_of(con, "lab_features") if name.startswith("last_")
    }
    from bedline.contract import _slug

    in_contract = {_slug(name) for name in LAB_FEATURES}
    if in_sql != in_contract:
        raise FeatureError(
            f"sql/05_labs.sql and contract.LAB_FEATURES disagree: "
            f"only in SQL {sorted(in_sql - in_contract)}, "
            f"only in the contract {sorted(in_contract - in_sql)}"
        )


def spot_check_cells(con: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    """D9: recompute a sample of cells in plain Python and compare with the SQL.

    Duplicating seventy aggregates the way the six gates were duplicated would
    cost several hundred lines to re-express the same arithmetic. A seeded
    sample catches the same class of error -- an aggregate reading the wrong
    rows -- for a fraction of it.
    """
    rows = con.execute(
        "SELECT patientunitstayid, count_heartrate, min_heartrate, max_heartrate, "
        "mean_heartrate, lab_results_in_window FROM feature_table "
        "WHERE count_heartrate > 0"
    ).fetchall()
    chooser = random.Random(SPOT_CHECK_SEED)
    sample = chooser.sample(rows, min(SPOT_CHECK_CELLS, len(rows)))
    checked: list[dict[str, Any]] = []
    for stay_id, count, low, high, mean, lab_results in sample:
        readings = [
            value
            for (value,) in con.execute(
                "SELECT value FROM vital_window WHERE stay_id = ? AND signal = 'heartrate'",
                [stay_id],
            ).fetchall()
        ]
        labs = con.execute(
            "SELECT COUNT(*) FROM lab_window WHERE stay_id = ?", [stay_id]
        ).fetchone()[0]
        if len(readings) != count:
            raise FeatureError(
                f"stay {stay_id}: count_heartrate is {count}, the window holds {len(readings)}"
            )
        if min(readings) != low or max(readings) != high:
            raise FeatureError(
                f"stay {stay_id}: heart-rate extremes {low}/{high} do not match the window"
            )
        if abs(sum(readings) / len(readings) - mean) > 1e-9:
            raise FeatureError(f"stay {stay_id}: mean_heartrate disagrees with the window")
        if labs != lab_results:
            raise FeatureError(
                f"stay {stay_id}: lab_results_in_window is {lab_results}, the window holds {labs}"
            )
        checked.append({"stay": str(stay_id), "readings": count, "lab_results": lab_results})
    return checked


def build(con: duckdb.DuckDBPyConnection | None = None) -> dict[str, Any]:
    """Build and check the table. Returns what the report needs to know."""
    con = con or connect()
    assert_window_is_respected(con)
    assert_lab_list_agrees(con)

    columns = columns_of(con, "feature_table")
    rows = con.execute("SELECT COUNT(*) FROM feature_table").fetchone()[0]
    cohort_rows = con.execute("SELECT COUNT(*) FROM cohort").fetchone()[0]
    assert_feature_table_shape(columns, rows, expected_rows=cohort_rows)

    duplicate = con.execute(
        "SELECT COUNT(*) FROM (SELECT patientunitstayid FROM feature_table "
        "GROUP BY 1 HAVING COUNT(*) > 1)"
    ).fetchone()[0]
    if duplicate:
        raise FeatureError(f"{duplicate} stays appear more than once in the feature table")

    assert_properties(con)
    spot = spot_check_cells(con)

    return {
        "rows": rows,
        "columns": len(columns),
        "column_names": columns,
        "blocks": {
            "admission": 10,
            "laboratory": 2 * len(LAB_FEATURES),
            "vital": 6 * len(VITAL_FEATURES),
            "device": len(DEVICE_FLAGS),
            "intensity": 3,
        },
        "spot_check": {"seed": SPOT_CHECK_SEED, "cells": len(spot)},
    }


def assert_properties(con: duckdb.DuckDBPyConnection) -> None:
    """Things that must hold whatever the data says (Plan 02, Tests and checks)."""
    for signal in VITAL_FEATURES:
        bad = con.execute(
            f"SELECT COUNT(*) FROM feature_table WHERE min_{signal} IS NOT NULL AND NOT "
            f"(min_{signal} <= mean_{signal} AND mean_{signal} <= max_{signal})"
        ).fetchone()[0]
        if bad:
            raise FeatureError(f"{bad} rows break min <= mean <= max for {signal}")
        disagree = con.execute(
            f"SELECT COUNT(*) FROM feature_table "
            f"WHERE (count_{signal} > 0) <> (min_{signal} IS NOT NULL)"
        ).fetchone()[0]
        if disagree:
            raise FeatureError(
                f"{disagree} rows have count_{signal} and min_{signal} disagreeing about "
                "whether the signal was measured"
            )
    from bedline.contract import _slug

    for name in LAB_FEATURES:
        slug = _slug(name)
        disagree = con.execute(
            f"SELECT COUNT(*) FROM feature_table WHERE measured_{slug} <> (last_{slug} IS NOT NULL)"
        ).fetchone()[0]
        if disagree:
            raise FeatureError(
                f"{disagree} rows have measured_{slug} and last_{slug} disagreeing; "
                "a flag must be false exactly when the value is null"
            )


def write(con: duckdb.DuckDBPyConnection) -> tuple[Path, Path]:
    """Write both files. Derived data under the ODbL, so both are git-ignored."""
    FEATURE_DIR.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY feature_table TO '{FEATURES_PATH}' (FORMAT PARQUET)")
    con.execute(f"COPY label_table TO '{LABELS_PATH}' (FORMAT PARQUET)")
    return FEATURES_PATH, LABELS_PATH


def load_features(con: duckdb.DuckDBPyConnection | None = None) -> duckdb.DuckDBPyConnection:
    """Read the written table back, for a check that reads the file not the view."""
    if not FEATURES_PATH.exists():
        raise FeatureError(
            f"no feature table at {FEATURES_PATH}. Run `uv run bedline features` to build it."
        )
    con = con or duckdb.connect()
    con.execute(
        f"CREATE OR REPLACE TEMP VIEW written_features AS "
        f"SELECT * FROM read_parquet('{FEATURES_PATH}')"
    )
    return con


__all__ = [
    "FEATURES_PATH",
    "LABELS_PATH",
    "SPOT_CHECK_SEED",
    "assert_lab_list_agrees",
    "assert_properties",
    "assert_window_is_respected",
    "build",
    "columns_of",
    "connect",
    "feature_columns",
    "load_features",
    "spot_check_cells",
    "write",
]
