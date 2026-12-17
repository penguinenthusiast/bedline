"""The cohort audit: what the gates removed, and what is left to model.

Milestone 1 fits nothing. Everything below is a count, a share or an order
statistic, written to reports/cohort-audit.json -- the single source for every
quantity this project quotes anywhere. tests/test_reported_figures.py reads
the README and the plan back and fails if any number in prose disagrees with
this file, which is the lesson the four finished projects each learned the
hard way: numbers computed in code stayed correct, numbers typed into prose
drifted.

Decision D8: every gate count is computed twice, once in DuckDB and once in
plain Python, and the two must agree. A disagreement means the contract was
ambiguous enough to be translated two different ways.
"""

from __future__ import annotations

import collections
import json
import statistics
from pathlib import Path
from typing import Any

import duckdb

from bedline import baseline as baseline_mod
from bedline import snapshot
from bedline.contract import (
    CONTRACT,
    DEFERRED_TABLES,
    PREDICTION_MINUTE,
    SNAPSHOT_ID,
    TABLES,
    WINDOW_END_MINUTE,
    WINDOW_START_MINUTE,
    ContractError,
    assert_unique_stays,
    parse_age,
    remaining_stay_days,
    utc_now_iso,
)
from bedline.gates import GATES, cohort, ladder, stays_with_in_window_lab

REPO_ROOT = snapshot.REPO_ROOT
SQL_DIR = REPO_ROOT / "sql"
REPORT_PATH = REPO_ROOT / "reports" / "cohort-audit.json"

#: Measured from the MIMIC-IV demo on 16 Dec 2026, while deciding D1. Recorded
#: here so the comparison in the plan has a source, and flagged because this
#: pipeline does not fetch MIMIC and cannot reproduce them. See docs/data-source.md.
MIMIC_IV_DEMO_COMPARISON: dict[str, Any] = {
    "snapshot": "mimic-iv-demo 2.2",
    "url": "https://physionet.org/content/mimic-iv-demo/2.2/",
    "measured_on": "2026-12-16",
    "reproduced_by_this_pipeline": False,
    "icu_stays": 140,
    "patients": 100,
    "hospital_admissions": 128,
    "stays_past_hour_24": 117,
    "patients_past_hour_24": 88,
    "in_hospital_deaths": 15,
    "median_charted_values_first_day": 1227,
    "median_distinct_itemids_first_day": 238,
    "stays_shorter_than_24h": 23,
    "chartevents_rows": 668862,
    "chartevents_before_intime": 2808,
    "chartevents_after_outtime": 204,
}

#: The full datasets one PhysioNet credentialing unlocks (D2). Published
#: figures from the dataset pages, not measured here.
CREDENTIALED_UPGRADE: dict[str, Any] = {
    "eicu_crd_full": {
        "unit_stays": 200859,
        "patients": 139367,
        "hospitals": 208,
        "units": 335,
        "access": "credentialed user + data use agreement",
    },
    "mimic_iv_3_1": {"access": "credentialed user + training + data use agreement"},
}


#: Figures an earlier revision of Plan 01 published, kept because the plan's own
#: revision note quotes them. A superseded figure is still a figure: recording it
#: here keeps tests/test_reported_figures.py total rather than carving out an
#: exception for the paragraph that explains the correction.
SUPERSEDED_FIGURES: list[dict[str, Any]] = [
    {
        "figure": "measurement_rate.busiest_hour_results",
        "was": 7746,
        "now": 7745,
        "revision": 3,
        "reason": "hourly buckets recomputed over the final cohort, not the wider hour-24 set",
    },
    {
        "figure": "measurement_rate.first_six_hours_share",
        "was": 32.4,
        "now": 32.3,
        "revision": 3,
        "reason": "same recomputation",
    },
    {
        "figure": "first_day_density.median_results_per_stay",
        "was": 38,
        "now": 39,
        "revision": 3,
        "reason": "same recomputation",
    },
    {
        "figure": "label.p75_days",
        "was": 2.81,
        "now": 2.82,
        "revision": 3,
        "reason": "percentile convention declared as nearest-rank",
    },
    {
        "figure": "label.p95_days",
        "was": 8.75,
        "now": 8.77,
        "revision": 3,
        "reason": "percentile convention declared as nearest-rank",
    },
    {
        "figure": "snapshot.tables_verified",
        "was": 7,
        "now": 5,
        "revision": 3,
        "reason": "seven files were downloaded while comparing two candidate datasets; "
        "this pipeline fetches and verifies five",
    },
]


def _connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for variable in ("patient", "lab"):
        con.execute(f"SET VARIABLE {variable} = ?", [str(snapshot.table_path(variable))])
    for name in ("01_gates.sql", "02_cohort.sql", "03_audit.sql"):
        con.execute((SQL_DIR / name).read_text(encoding="utf-8"))
    return con


def _one_row(con: duckdb.DuckDBPyConnection, view: str) -> dict[str, Any]:
    """One row as a dict. Deliberately no pandas: M1's whole dependency list is
    DuckDB and Pydantic, and a dataframe would add numpy for one fetch."""
    cursor = con.execute(f"SELECT * FROM {view}")
    row = cursor.fetchone()
    if row is None:
        raise ContractError(f"view {view} returned no rows")
    return {column[0]: value for column, value in zip(cursor.description, row, strict=True)}


def _sql_ladder(con: duckdb.DuckDBPyConnection) -> list[dict[str, int]]:
    remaining = con.execute("SELECT * FROM gate_remaining").fetchone()
    alone = con.execute("SELECT * FROM gate_fails_alone").fetchone()
    total = remaining[-1]
    rows: list[dict[str, int]] = []
    previous = total
    for index, gate in enumerate(GATES):
        left = remaining[index]
        rows.append(
            {
                "id": gate.id,
                "remaining": left,
                "removed_in_order": previous - left,
                "fails_alone": alone[index],
            }
        )
        previous = left
    return rows


def _python_ladder() -> tuple[list[dict[str, int]], list[dict[str, str]]]:
    patients = list(snapshot.read_rows("patient"))
    labs = stays_with_in_window_lab(snapshot.read_rows("lab"))
    rungs = [
        {
            "id": rung.id,
            "remaining": rung.remaining,
            "removed_in_order": rung.removed_in_order,
            "fails_alone": rung.fails_alone,
        }
        for rung in ladder(patients, labs)
    ]
    return rungs, cohort(patients, labs)


def _cross_check(sql_rows: list[dict[str, int]], py_rows: list[dict[str, int]]) -> None:
    """D8: the SQL and the Python must agree gate by gate."""
    for sql_row, py_row in zip(sql_rows, py_rows, strict=True):
        if sql_row != py_row:
            raise ContractError(
                f"gate {sql_row['id']}: SQL says {sql_row}, Python says {py_row}. "
                "The contract is ambiguous; fix it before trusting either count."
            )


def build_report() -> dict[str, Any]:
    manifest = snapshot.verify()
    con = _connect()

    sql_rungs = _sql_ladder(con)
    py_rungs, py_cohort = _python_ladder()
    _cross_check(sql_rungs, py_rungs)

    stay_ids = [row["patientunitstayid"] for row in py_cohort]
    assert_unique_stays(stay_ids)

    labels = [remaining_stay_days(row["unitdischargeoffset"]) for row in py_cohort]
    base = baseline_mod.median_baseline(labels)

    shape = _one_row(con, "cohort_shape")
    repeats = _one_row(con, "repeat_structure")
    placement = _one_row(con, "lab_placement")
    exits = con.execute("SELECT * FROM exit_breakdown").fetchall()
    stay_types = con.execute("SELECT * FROM stay_type_breakdown").fetchall()
    hours = con.execute(
        "SELECT hour, results, running_results, all_results FROM lab_hours_cumulative"
    ).fetchall()
    density = con.execute("SELECT results, distinct_names FROM cohort_lab_density").fetchall()
    edge = dict(con.execute("SELECT minute, results FROM window_edge").fetchall())

    by_hour = {int(hour): int(results) for hour, results, _run, _all in hours}
    all_results = int(hours[0][3]) if hours else 0
    first_six = sum(by_hour.get(hour, 0) for hour in range(6))
    quietest = min(by_hour, key=lambda h: by_hour[h])
    busiest = max(by_hour, key=lambda h: by_hour[h])

    results_per_stay = sorted(int(r) for r, _n in density)
    names_per_stay = sorted(int(n) for _r, n in density)

    # Missingness over the whole patient table, before any gate.
    patients = list(snapshot.read_rows("patient"))
    missing_fields = (
        "age",
        "gender",
        "unitdischargestatus",
        "unitdischargeoffset",
        "admissionweight",
        "admissionheight",
        "apacheadmissiondx",
        "unitadmitsource",
    )
    missingness = {
        field: {
            "blank": sum(1 for row in patients if not str(row.get(field, "")).strip()),
            "of": len(patients),
        }
        for field in missing_fields
    }
    age_capped_all = sum(1 for row in patients if parse_age(row.get("age"))[1])

    patient_stays = collections.Counter(row["uniquepid"] for row in py_cohort)

    report: dict[str, Any] = {
        "generated_utc": utc_now_iso(),
        "milestone": "M1",
        "fits_nothing": True,
        "contract": CONTRACT.model_dump(),
        "snapshot": {
            "snapshot_id": SNAPSHOT_ID,
            "doi": manifest.doi,
            "licence": manifest.licence,
            "citation": manifest.citation,
            "pulled_utc": manifest.pulled_utc,
            "tables_fetched": list(TABLES),
            "tables_verified": len(manifest.files),
            "tables_deferred_to_m2": list(DEFERRED_TABLES),
            "files": [record.model_dump() for record in manifest.files],
        },
        "gate_ladder": [
            {"id": gate.id, "rule": gate.rule, **{k: v for k, v in row.items() if k != "id"}}
            for gate, row in zip(GATES, sql_rungs, strict=True)
        ],
        "source_rows": {
            "unit_stays": sql_rungs[0]["remaining"],
            "patients": len({row["uniquepid"] for row in patients}),
            "hospital_stays": len({row["patienthealthsystemstayid"] for row in patients}),
            "hospitals": len({row["hospitalid"] for row in patients}),
        },
        "cohort": {
            "stays": int(shape["stays"]),
            "patients": int(shape["patients"]),
            "hospital_stays": int(shape["hospital_stays"]),
            "hospitals": int(shape["hospitals"]),
            "patients_with_more_than_one_stay": int(repeats["patients_with_repeats"]),
            "max_stays_for_one_patient": int(repeats["max_stays_one_patient"]),
            "age_capped_in_cohort": int(shape["age_capped"]),
            "age_capped_in_source": age_capped_all,
            "exit_alive": int(shape["exit_alive"]),
            "exit_died_in_unit": int(shape["exit_died"]),
            "hospital_deaths": int(shape["hospital_deaths"]),
            "died_after_leaving_icu": int(shape["hospital_deaths"]) - int(shape["exit_died"]),
            "exit_breakdown": {str(k): int(v) for k, v in exits},
            "stay_type_breakdown": {str(k): int(v) for k, v in stay_types},
            "stays_per_patient_histogram": dict(
                sorted(collections.Counter(patient_stays.values()).items())
            ),
        },
        "label": baseline_mod.label_shape(labels),
        "median_baseline": base.as_dict(),
        "lab_table": {
            "rows_total": int(placement["rows_total"]),
            "before_unit_admission": int(placement["before_admission"]),
            "inside_window": int(placement["in_window"]),
            "after_unit_discharge": int(placement["after_unit_discharge"]),
            "window": [WINDOW_START_MINUTE, WINDOW_END_MINUTE],
        },
        "first_day_density": {
            "cohort_stays_measured": len(results_per_stay),
            "median_results_per_stay": int(statistics.median(results_per_stay)),
            "median_distinct_names_per_stay": int(statistics.median(names_per_stay)),
            "min_results_per_stay": results_per_stay[0],
            "max_results_per_stay": results_per_stay[-1],
        },
        "measurement_rate": {
            "cohort_results_in_first_day": all_results,
            "results_by_hour": {str(h): by_hour.get(h, 0) for h in range(24)},
            "busiest_hour": busiest,
            "busiest_hour_results": by_hour[busiest],
            "quietest_hour": quietest,
            "quietest_hour_results": by_hour[quietest],
            "first_six_hours_share": round(100 * first_six / all_results, 1),
        },
        "window_edge": {
            "note": (
                "lab results at the minutes either side of the closed end of the "
                "window; this is what the word 'closed' is worth in rows"
            ),
            "minute_1439": int(edge.get(1439, 0)),
            "minute_1440_included": int(edge.get(WINDOW_END_MINUTE, 0)),
            "minute_1441_excluded": int(edge.get(1441, 0)),
        },
        "missingness": missingness,
        "alternatives": {"mimic_iv_demo": MIMIC_IV_DEMO_COMPARISON},
        "superseded_figures": SUPERSEDED_FIGURES,
        "credentialed_upgrade": CREDENTIALED_UPGRADE,
        "prediction_minute": PREDICTION_MINUTE,
    }
    con.close()
    return report


def write_report(report: dict[str, Any] | None = None, path: Path = REPORT_PATH) -> Path:
    report = report if report is not None else build_report()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return path


def load_report(path: Path = REPORT_PATH) -> dict[str, Any]:
    if not path.exists():
        raise ContractError(f"no audit report at {path}. Run `uv run bedline audit` to build it.")
    return json.loads(path.read_text(encoding="utf-8"))
