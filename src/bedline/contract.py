"""The prediction-time contract, and the errors raised when it is broken.

This module is the written agreement the rest of Bedline is judged against.
Every constant here is a decision from Plan 01, and the decision number is
named beside it. Changing one of these values is a change to the contract, not
a tweak: it is recorded as a disclosed deviation in docs/prediction-contract.md.

The companion SQL in sql/01_gates.sql and sql/02_cohort.sql states the same
rules a second time. Decision D8 requires the two to agree, and
tests/test_gates.py asserts it.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Iterable, Sequence

from pydantic import BaseModel, ConfigDict

# ---------------------------------------------------------------------------
# The snapshot this contract is written against (D1).
# ---------------------------------------------------------------------------

SNAPSHOT_ID = "eicu-crd-demo-2.0"
SOURCE_URL = "https://physionet.org/files/eicu-crd-demo/2.0/"
SOURCE_CHECKSUMS_URL = SOURCE_URL + "SHA256SUMS.txt"
SOURCE_DOI = "10.13026/gxmm-es70"
SOURCE_LICENCE = "Open Data Commons Open Database License (ODbL) v1.0"
SOURCE_CITATION = (
    "Johnson, A., Pollard, T., Badawi, O., & Raffa, J. (2019). eICU Collaborative "
    "Research Database Demo (version 2.0). PhysioNet. RRID:SCR_007345. "
    "https://doi.org/10.13026/gxmm-es70"
)

#: The five tables M1 pulls. The demo publishes 31; the rest are recorded as
#: unused rather than quietly ignored (see UNUSED_TABLES).
TABLES: tuple[str, ...] = (
    "patient",
    "lab",
    "vitalPeriodic",
    "apachePatientResult",
    "hospital",
)

#: Fetched and checksummed, but not read in M1. The first-day vital-sign audit
#: is M2 work; M1's density figures come from the lab table.
DEFERRED_TABLES: tuple[str, ...] = ("vitalPeriodic",)

# ---------------------------------------------------------------------------
# Time (D4). eICU stores every event as minutes from unit admission, so the
# prediction-time rule is one comparison rather than date arithmetic.
# ---------------------------------------------------------------------------

MINUTES_PER_DAY = 1440

#: Time zero is unit admission, offset 0.
TIME_ZERO_MINUTE = 0

#: The prediction is made at the end of hour 24.
PREDICTION_MINUTE = 1440

#: The feature window is the CLOSED interval [0, 1440]. Rows outside it are
#: dropped before aggregation, never filtered afterwards.
WINDOW_START_MINUTE = 0
WINDOW_END_MINUTE = 1440

# ---------------------------------------------------------------------------
# Keys (D7).
# ---------------------------------------------------------------------------

#: One row of analysis per unit stay. Uniqueness is asserted, never assumed.
STAY_KEY = "patientunitstayid"

#: Evaluation folds are grouped by the patient, not the stay and not the
#: hospital stay. 198 patients in the cohort hold more than one eligible stay.
SPLIT_KEY = "uniquepid"

# ---------------------------------------------------------------------------
# ICU exit (D5). Both modes end bed occupancy and both stay in the label; the
# mode is carried beside every result rather than folded into it.
# ---------------------------------------------------------------------------

EXIT_ALIVE = "Alive"
EXIT_DIED = "Expired"
EXIT_MODES: tuple[str, ...] = (EXIT_ALIVE, EXIT_DIED)

# ---------------------------------------------------------------------------
# Age. eICU records ages above 89 as the string "> 89" rather than a number.
# 63 stays in the cohort carry it. The contract declares the handling so the
# value can never silently become 0, NaN or None.
# ---------------------------------------------------------------------------

AGE_CAPPED_LITERAL = "> 89"

#: The declared floor for a capped age. It is a floor, not an estimate, and
#: anything computed from it is reported with the capped count beside it.
AGE_CAPPED_FLOOR = 90

# ---------------------------------------------------------------------------
# Columns that only become true at or after unit discharge. A feature built
# from any of these is a time machine however innocent the name looks, and no
# timestamp comparison can catch it -- the value carries no timestamp at all.
# This list is the result of reading the data dictionary once, in M1, so that
# M2 does not have to trust memory. Rung 3 of the boundary ladder.
# ---------------------------------------------------------------------------

DISCHARGE_TIME_COLUMNS: frozenset[str] = frozenset(
    {
        # patient
        "unitdischargeoffset",
        "unitdischargestatus",
        "unitdischargelocation",
        "unitdischargetime24",
        "hospitaldischargeoffset",
        "hospitaldischargestatus",
        "hospitaldischargelocation",
        "hospitaldischargetime24",
        "hospitaldischargeyear",
        "dischargeweight",
        # apachePatientResult: scored at unit discharge, every column of it
        "actualiculos",
        "actualhospitallos",
        "actualicumortality",
        "actualhospitalmortality",
        "predictediculos",
        "predictedhospitallos",
        "predictedicumortality",
        "predictedhospitalmortality",
        "apachescore",
        "unabridgedunitlos",
        "unabridgedhosplos",
        "unabridgedactualventdays",
    }
)

#: Whole tables that exist only at discharge time.
DISCHARGE_TIME_TABLES: frozenset[str] = frozenset({"apachePatientResult"})

# ---------------------------------------------------------------------------
# M2, the feature table. Plan 02 decides each of these from a measurement; the
# decision number is named beside it, and the figure that settled it is in
# reports/feature-audit.json.
# ---------------------------------------------------------------------------

#: D1. The laboratory tests at least 70% of the cohort actually has. The
#: coverage curve is flat between 60% and 70%, so this threshold is where the
#: data stops offering more rather than a round number. Held here, and checked
#: against the snapshot by tests/test_features.py: if a refresh moves coverage,
#: the list has to be re-decided rather than silently drifting.
LAB_FEATURES: tuple[str, ...] = (
    "sodium",
    "BUN",
    "creatinine",
    "glucose",
    "potassium",
    "chloride",
    "calcium",
    "Hct",
    "Hgb",
    "WBC x 1000",
    "bicarbonate",
    "platelets x 1000",
    "RBC",
    "MCV",
    "MCHC",
    "MCH",
    "RDW",
    "anion gap",
)

#: The coverage a laboratory test must clear to earn a column (D1).
LAB_COVERAGE_THRESHOLD = 0.70

#: D3. The monitor signals dense enough for six aggregates each: measured at
#: 96.7%, 96.2% and 89.1% of the cohort, with a median of 285 readings a stay.
VITAL_FEATURES: tuple[str, ...] = ("heartrate", "sao2", "respiration")

#: The aggregates computed for each of those, inside the window only.
VITAL_AGGREGATES: tuple[str, ...] = ("count", "min", "max", "mean", "last", "slope")

#: D4. Signals too sparse to carry a number, kept as the fact that a device was
#: in place and producing readings during the first day. Column name -> the
#: eICU columns it is read from. ST-segment monitoring is three leads and the
#: flag is true if any of them reported, because the question is whether the
#: monitoring was running, not which lead happened to be charted.
DEVICE_FLAGS: dict[str, tuple[str, ...]] = {
    "has_arterial_line": ("systemicsystolic",),
    "has_central_line": ("cvp",),
    "has_pa_catheter": ("pasystolic",),
    "has_icp_monitor": ("icp",),
    "has_st_monitoring": ("st1", "st2", "st3"),
}

#: Admission-time columns from `patient`. Every one of these is settled before
#: the patient reaches the unit, so none can reach past the prediction time.
ADMISSION_FEATURES: tuple[str, ...] = (
    "age_years",
    "age_is_capped",
    "gender",
    "unittype",
    "unitstaytype",
    "unitadmitsource",
    "admissionweight",
    "admissionheight",
    "unitvisitnumber",
    "hospital_admit_offset",
)

#: Counts of how much measuring happened in the window.
INTENSITY_FEATURES: tuple[str, ...] = (
    "lab_results_in_window",
    "distinct_labs_in_window",
    "vital_readings_in_window",
)

#: D7. Evaluation splits. Five folds grouped by patient is the contracted one;
#: the hospital-held-out split is a second, stricter report.
N_FOLDS = 5
FOLD_SEED = 7
HOSPITAL_HOLDOUT_SHARE = 0.20

#: A column the feature table must never carry: it is the answer.
LABEL_COLUMN = "remaining_stay_days"


# ---------------------------------------------------------------------------
# Errors. Each one names a rung of the boundary ladder in Plan 01.
# ---------------------------------------------------------------------------


class ContractError(Exception):
    """Base class: something broke the written contract."""


class SnapshotError(ContractError):
    """The frozen data is not the data the manifest says it is."""


class BoundaryError(ContractError):
    """A value from outside the feature window reached a feature."""


class CohortError(ContractError):
    """A stay that the eligibility gates exclude was treated as eligible."""


class LeakageError(ContractError):
    """The same patient appeared on both sides of an evaluation split."""


class ProtocolError(ContractError):
    """The headline metric or horizon differs from the one fixed in advance."""


class FeatureError(ContractError):
    """The feature table is not the shape the contract says it is."""


# ---------------------------------------------------------------------------
# The contract as a typed object, so it can be written to the audit report and
# read back by a test. extra="forbid": a misspelled field fails loudly.
# ---------------------------------------------------------------------------


class PredictionContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    snapshot_id: str = SNAPSHOT_ID
    time_zero: str = "unit admission (offset 0)"
    prediction_minute: int = PREDICTION_MINUTE
    window_start_minute: int = WINDOW_START_MINUTE
    window_end_minute: int = WINDOW_END_MINUTE
    label: str = "remaining ICU stay in days = (unitdischargeoffset - 1440) / 1440"
    eligibility: str = "unitdischargeoffset > 1440, a strict inequality"
    stay_key: str = STAY_KEY
    split_key: str = SPLIT_KEY
    exit_modes: tuple[str, ...] = EXIT_MODES
    headline_metric: str = "mean_absolute_error_days"
    pre_admission_measurements: str = "excluded in M1 (D6); a declared M2 sensitivity"
    permitted_output: str = (
        "patient-level retrospective estimates and explicitly simulated occupancy; "
        "never a forecast of a named ward"
    )


CONTRACT = PredictionContract()


# ---------------------------------------------------------------------------
# The rules, as functions. The SQL says the same thing; D8 makes them agree.
# ---------------------------------------------------------------------------


def as_offset(raw: object) -> int | None:
    """Read an eICU offset. Blank or unreadable becomes None, never 0.

    Returning 0 for a blank would quietly make an unrecorded discharge look
    like an instant one, which is the kind of silent coercion gate G2 exists
    to catch.
    """
    if raw is None:
        return None
    if isinstance(raw, int):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def in_window(offset: object) -> bool:
    """True if a measurement may be used, i.e. its offset is in [0, 1440].

    Negative offsets -- 22.4% of the demo's lab rows -- are measurements taken
    before the patient entered the unit. D6 excludes them in M1.
    """
    value = as_offset(offset)
    return value is not None and WINDOW_START_MINUTE <= value <= WINDOW_END_MINUTE


def is_eligible_duration(offset: object) -> bool:
    """Gate G3: the stay must still be running at minute 1,440, strictly."""
    value = as_offset(offset)
    return value is not None and value > PREDICTION_MINUTE


def remaining_stay_days(offset: object) -> float:
    """The label (D4): days of ICU stay left at the prediction time.

    Raises CohortError rather than returning a negative number, because a
    negative remaining stay means an ineligible stay slipped through G3.
    """
    value = as_offset(offset)
    if not is_eligible_duration(value):
        raise CohortError(
            f"stay has unitdischargeoffset {value!r}; gate G3 requires > {PREDICTION_MINUTE}"
        )
    return (value - PREDICTION_MINUTE) / MINUTES_PER_DAY


def parse_age(raw: object) -> tuple[int | None, bool]:
    """Return (years, is_capped) for an eICU age.

    ``"> 89"`` returns (90, True): a declared floor, flagged, never a silent 0
    or null. A blank returns (None, False). Anything else unreadable also
    returns (None, False) rather than guessing.
    """
    if raw is None:
        return (None, False)
    text = str(raw).strip()
    if not text:
        return (None, False)
    if text == AGE_CAPPED_LITERAL:
        return (AGE_CAPPED_FLOOR, True)
    try:
        return (int(text), False)
    except ValueError:
        return (None, False)


def assert_feature_sources(columns: Iterable[str], *, table: str | None = None) -> None:
    """Rung 3: refuse any feature built from a column finalised at discharge.

    No timestamp check can find these, because the values carry no timestamp.
    They are caught by name, from the list the data dictionary was read for.
    """
    if table is not None and table in DISCHARGE_TIME_TABLES:
        raise BoundaryError(
            f"table {table} is finalised at unit discharge and cannot supply features"
        )
    offending = sorted(c for c in columns if c in DISCHARGE_TIME_COLUMNS)
    if offending:
        raise BoundaryError(
            f"feature source {offending[0]!r} is finalised at unit discharge; "
            f"the prediction is made at minute {PREDICTION_MINUTE}"
        )


def assert_measurement_in_window(offset: object, *, feature: str, stay_id: object) -> int:
    """Rungs 1 and 2: refuse a measurement from outside the window."""
    value = as_offset(offset)
    if value is None:
        raise BoundaryError(f"feature {feature} for stay {stay_id} has no usable offset")
    if value > WINDOW_END_MINUTE:
        raise BoundaryError(
            f"feature {feature} for stay {stay_id} used labresultoffset {value}; "
            f"the window ends at {WINDOW_END_MINUTE}"
        )
    if value < WINDOW_START_MINUTE:
        raise BoundaryError(
            f"feature {feature} for stay {stay_id} used labresultoffset {value}; "
            f"window is the closed interval "
            f"[{WINDOW_START_MINUTE}, {WINDOW_END_MINUTE}]"
        )
    return value


def assert_no_patient_overlap(
    train_split_keys: Iterable[object], heldout_split_keys: Iterable[object]
) -> None:
    """Rung 5: the same patient may not sit on both sides of the exam.

    M1 draws no folds (that is M2). It writes the rule down and tests it, so
    that M2 has an assertion to call rather than a convention to remember.
    """
    train = {str(k) for k in train_split_keys}
    heldout = {str(k) for k in heldout_split_keys}
    shared = sorted(train & heldout)
    if shared:
        raise LeakageError(
            f"{SPLIT_KEY} {shared[0]} is in both the training fold and the held-out fold "
            f"({len(shared)} patient(s) shared in all)"
        )


def assert_unique_stays(stay_ids: Sequence[object]) -> None:
    """One row of analysis per unit stay, asserted rather than assumed."""
    seen: set[str] = set()
    for raw in stay_ids:
        key = str(raw)
        if key in seen:
            raise CohortError(f"{STAY_KEY} {key} appears more than once in the cohort")
        seen.add(key)


def assert_headline_metric(metric: str) -> None:
    """Rung 6: the metric is fixed before fitting, not chosen after seeing it."""
    if metric != CONTRACT.headline_metric:
        raise ProtocolError(
            f"headline metric {metric!r} differs from the contract's {CONTRACT.headline_metric!r}"
        )


def feature_columns() -> tuple[str, ...]:
    """Every column the feature table carries, in order. The label is not here."""
    labs = tuple(f"{part}_{_slug(name)}" for name in LAB_FEATURES for part in ("last", "measured"))
    vitals = tuple(
        f"{aggregate}_{signal}" for signal in VITAL_FEATURES for aggregate in VITAL_AGGREGATES
    )
    return (
        (STAY_KEY,) + ADMISSION_FEATURES + labs + vitals + tuple(DEVICE_FLAGS) + INTENSITY_FEATURES
    )


def _slug(labname: str) -> str:
    """A SQL-safe column suffix for a laboratory name such as 'WBC x 1000'."""
    out = []
    for character in labname.lower():
        out.append(character if character.isalnum() else "_")
    slug = "".join(out)
    while "__" in slug:
        slug = slug.replace("__", "_")
    return slug.strip("_")


def assert_no_label_column(columns: Iterable[str]) -> None:
    """The feature table may not carry the answer (Plan 02, "What gets built").

    Keeping the label in another file costs one join and removes a whole class
    of accident, starting with a careless SELECT *.
    """
    present = sorted(c for c in columns if c == LABEL_COLUMN or c.startswith("remaining_"))
    if present:
        raise FeatureError(
            f"feature table carries {present[0]!r}, which is the label; "
            "it belongs in labels.parquet, joined only when a score is computed"
        )


def assert_feature_table_shape(columns: Sequence[str], rows: int, *, expected_rows: int) -> None:
    """One row per eligible stay, and exactly the columns the contract names."""
    assert_no_label_column(columns)
    assert_feature_sources(columns)
    expected = feature_columns()
    if tuple(columns) != expected:
        missing = [c for c in expected if c not in columns]
        extra = [c for c in columns if c not in expected]
        raise FeatureError(
            f"feature table has {len(columns)} columns, the contract names {len(expected)}"
            + (f"; missing {missing[:3]}" if missing else "")
            + (f"; unexpected {extra[:3]}" if extra else "")
        )
    if rows != expected_rows:
        raise FeatureError(f"feature table has {rows} rows; the cohort holds {expected_rows} stays")


def assert_fitted_inside_fold(fitted_on_rows: int, training_fold_rows: int) -> None:
    """Rung 5: a fitted step may only see the training fold.

    M2 fits nothing, so M2 cannot break this. It writes the assertion down and
    tests it, so that M3 has something to call rather than a convention to
    remember.
    """
    if fitted_on_rows != training_fold_rows:
        raise LeakageError(
            f"imputation was fitted on {fitted_on_rows} rows; "
            f"the training fold holds {training_fold_rows}"
        )


def utc_now_iso() -> str:
    return _dt.datetime.now(_dt.UTC).replace(microsecond=0).isoformat()
