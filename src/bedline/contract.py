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
from collections.abc import Iterable, Mapping, Sequence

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
# M3, the model. Plan 03 decides each of these from a measurement taken before
# the plan was written, so that none of them could be chosen after seeing a
# score. The decision number is named beside each, and the figure that settled
# it is in reports/model-audit.json.
# ---------------------------------------------------------------------------

#: D2. Every variant that was measured, in the order Plan 03's table prints
#: them. Two of the seven lose to the baseline and both are published. A
#: variant tried later is an ADDITION to this tuple, never a replacement for
#: it -- that is rung 3 of the M3 leak ladder, and the reason the tuple exists
#: rather than a single name.
VARIANTS: tuple[str, ...] = (
    "median_baseline",
    "mean_baseline",
    "ridge_raw",
    "gradient_boosting_squared",
    "ridge_log",
    "gradient_boosting_absolute",
    "gradient_boosting_log",
)

#: D2. The variant the headline is reported from. Fixed here before M3 ran,
#: and the only one assert_headline_variant will accept.
HEADLINE_VARIANT = "gradient_boosting_log"

#: D2. The transform the two "log" variants are fitted through. log1p rather
#: than log because the label can be a fraction of a day: gate G3 admits a
#: stay that ends one minute after the prediction, whose label is 1/1440.
LABEL_TRANSFORM = "log1p"

#: The estimator's seed. Trees are deterministic given it, so a rerun that
#: moved a figure would mean the data moved, not the shuffle.
MODEL_SEED = 0

#: D4. Split conformal calibration takes this share of the TRAINING fold's
#: patients. Of patients and not of rows, because a patient holding two stays
#: has to land wholly on one side or the calibration sees its own fitting set.
CALIBRATION_SHARE = 0.30
CALIBRATION_SEED = 11

#: D4. The levels the interval is published at. Both are reported with their
#: measured coverage, their median width and their coverage on the long tail,
#: because a calibrated interval too wide to act on is a result and not a
#: failure to hide.
CONFORMAL_LEVELS: tuple[float, ...] = (0.80, 0.90)

#: D8. The secondary question: will this stay run more than a further week?
#: Reported as a ranking, where the same features are usable, rather than as
#: the regression, where they are not.
TAIL_THRESHOLD_DAYS = 7.0

#: D5. Where the slice table cuts: the label's quartiles, plus its 90th
#: percentile so the long tail is visible apart from the top quarter.
SLICE_PERCENTILES: tuple[int, ...] = (25, 50, 75, 90)

#: The paired bootstrap behind the confidence interval on the gain. Paired,
#: because the two methods are scored on the same stays and the question is
#: whether the DIFFERENCE excludes zero.
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 23


# ---------------------------------------------------------------------------
# M4: the occupancy simulation. Nothing here is fitted. Every constant below
# is either a measurement taken before Plan 04 was written, or an assumption
# the plan names as an assumption. The measured ones carry their figure.
# ---------------------------------------------------------------------------

#: D2. Where a simulated patient's length of stay comes from. All four are
#: measured and published; only three may be run. The fourth is named here
#: precisely so it can be refused by name rather than forgotten.
SERVICE_TIME_SOURCES: tuple[str, ...] = (
    "measured",
    "baseline_spread",
    "model_spread",
    "model_point",
)

#: D2. The source the headline scenario uses: M3's estimate plus an error
#: drawn independently from M3's measured residual pool.
HEADLINE_SERVICE_TIMES = "model_spread"

#: D2 / leak rung 3. The one source with no spread attached. Measured at
#: 13.81 beds against the cohort's own 19.88 under the same arrivals -- a
#: third of the unit -- which is why it is a refusal and not a warning.
SPREADLESS_SERVICE_TIMES = "model_point"

#: D2. Which patients a simulated ward admits. The quarters are ranked by
#: M3's estimate, which is the only thing M3 is good enough at to be worth
#: using here: on the whole cohort the model buys nothing, and on a ward
#: whose mix is not the cohort's it is the difference between 20 beds and 33.
PATIENT_MIXES: tuple[str, ...] = ("whole_cohort", "sicker_quarter", "easier_quarter")

#: The share of the cohort a "quarter" mix admits.
MIX_SHARE = 0.25

#: D4. When in the day patients arrive. "flat" is a homogeneous Poisson
#: process; "measured" uses the cohort's own admission hours, which swing
#: 5.1-fold across the day and change mean occupancy by about a quarter of a
#: bed. Implemented, off by default, and documented as not mattering.
HOUR_PROFILES: tuple[str, ...] = ("flat", "measured")
HOURS_PER_DAY = 24

#: D6. Measured: averaged over 1,200 runs, an initially empty unit comes
#: within 2% of its settled occupancy and stays there somewhere between day
#: 25 and day 34, depending on the seed block. Declared at 35, ABOVE that
#: range rather than inside it, because a scenario may not record from before
#: this day and the cost of being generous is a tenth of a second.
#:
#: Measured as "from which day does it stay within 2%", not "which day does
#: it first touch 2%": a trace climbing through its own settled level crosses
#: it early by luck, and that figure moves by eighty days between blocks.
#: assert_warm_up_is_enough is what makes the number bite, and
#: tests/test_occupancy.py checks the audit's measurement is still under it.
SETTLING_DAYS = 35

#: D6. What the named scenarios use. Nearly twice the declared settling time,
#: because discarding too much costs a tenth of a second and discarding too
#: little produces a number that is quietly optimistic.
DEFAULT_WARM_UP_DAYS = 60
DEFAULT_RECORDED_DAYS = 365

#: D6. Measured over 2,000 runs: one run's mean occupancy has a standard
#: deviation of about 0.70 beds, so 48 to 52 runs are where the standard
#: error of the mean falls below a tenth of a bed. Declared at 55, above that
#: range. Below it a scenario is a draw rather than an answer.
#:
#: Measured over 400 runs instead, the same figure wanders between 44 and 59,
#: which is why the audit spends 2,000 on it: a constant that decides whether
#: a result is admissible should not itself be a draw.
MIN_RUNS = 55
DEFAULT_RUNS = 200

#: Each run of a scenario is seeded with the scenario's own seed plus the run
#: index, so a scenario is reproducible as a whole and no two runs inside it
#: share a shuffle.
SIMULATION_SEED = 1000

#: D1. One arrival into the simulation is a patient crossing the prediction
#: minute, not a patient admitted to the unit. The service time is then
#: exactly the label M1 defined, and the boundary never re-enters the
#: simulation through the back door.
ARRIVAL_MEANS = "a patient crossing minute 1440, not a unit admission"

#: D5. A patient a full unit cannot admit is refused and counted, never
#: queued. An ICU at capacity diverts; it does not hold a waiting room, and a
#: queue would invent a mechanism the demo says nothing about.
FULL_UNIT_POLICY = "refuse and count"

#: D7. Why no scenario is ever compared against a real occupancy series: the
#: demo records a discharge year and a time of day, never a date.
NO_VALIDATION_REASON = (
    "the eICU demo carries a discharge year and a time of day but no date, so no "
    "admission timeline can be rebuilt and no real occupancy series exists to "
    "compare a simulated one against"
)

#: Words a simulation report may not use about itself (D7). The permitted
#: output has been fixed in CONTRACT since M1; this is the list that makes it
#: enforceable on prose rather than only on intent.
FORECAST_WORDS: tuple[str, ...] = ("forecast", "will occupy", "prediction of occupancy")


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


class ScenarioError(ContractError):
    """A simulated scenario is incomplete, unstated, or not one we may run."""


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


def model_feature_count() -> int:
    """How many columns a fitted model is handed: every feature, not the key."""
    return len(feature_columns()) - 1


def assert_headline_variant(variant: str) -> None:
    """Rung 3: the winner was named before the scores, not after them.

    Fitting more variants is encouraged; reporting a different one as the
    headline because it scored better is the leak this refuses. The seven in
    VARIANTS were all measured before Plan 03 was written and all seven are
    published.
    """
    if variant not in VARIANTS:
        raise ProtocolError(
            f"variant {variant!r} is not one of the {len(VARIANTS)} the contract declares; "
            "a new variant is an addition to that list, published beside the others"
        )
    if variant != HEADLINE_VARIANT:
        raise ProtocolError(
            f"headline variant {variant!r} differs from the contract's {HEADLINE_VARIANT!r}; "
            "the contract fixed it before any model was fitted"
        )


def assert_model_feature_count(fitted_columns: int) -> None:
    """Rung 4: dropping the columns that did not help is selection on the test.

    The device flags are worth 0.003 days. Removing them after measuring that
    would improve the headline by a hair and would be feature selection
    performed on the folds the model is scored against.
    """
    expected = model_feature_count()
    if fitted_columns != expected:
        raise FeatureError(
            f"model was fitted on {fitted_columns} columns; the contract names {expected}"
        )


def assert_calibration_outside_test_fold(
    calibration_folds: Iterable[object], test_fold: object
) -> None:
    """Rung 2: conformal calibration may not touch the fold it will be scored on.

    The subtle one, and the one that looks like success: calibrating on the
    test fold produces coverage that is flawless and meaningless, because the
    width was chosen to fit the answers it is about to be marked against.
    """
    drawn = sum(1 for fold in calibration_folds if str(fold) == str(test_fold))
    if drawn:
        raise LeakageError(
            f"conformal calibration drew {drawn} rows from the test fold; "
            "it may only use the training fold"
        )


def assert_calibration_disjoint(
    fitting_split_keys: Iterable[object], calibration_split_keys: Iterable[object]
) -> None:
    """Rung 2, by patient: the calibration set is not part of the fitting set.

    assert_no_patient_overlap says the same thing about folds. This one names
    the two sides so the message says which split went wrong.
    """
    fitting = {str(k) for k in fitting_split_keys}
    calibration = {str(k) for k in calibration_split_keys}
    shared = sorted(fitting & calibration)
    if shared:
        raise LeakageError(
            f"{SPLIT_KEY} {shared[0]} is in both the fitting part and the conformal "
            f"calibration part ({len(shared)} patient(s) shared in all); the residuals "
            "would be measured on rows the model was fitted on"
        )


def assert_predictions_cover_cohort(stay_ids: Sequence[object], *, expected_stays: int) -> None:
    """One prediction per stay, from the fold that did not train on it."""
    assert_unique_stays(stay_ids)
    if len(stay_ids) != expected_stays:
        raise ProtocolError(
            f"predictions cover {len(stay_ids)} stays; the cohort holds {expected_stays}"
        )


def assert_slices_partition(counts: Iterable[int], *, expected_stays: int, cut: str) -> None:
    """A slice table that does not add up is a slice table that hides a stay."""
    total = sum(counts)
    if total != expected_stays:
        raise ProtocolError(
            f"the {cut} slices hold {total} stays between them; the cohort holds {expected_stays}"
        )


def utc_now_iso() -> str:
    return _dt.datetime.now(_dt.UTC).replace(microsecond=0).isoformat()


# ---------------------------------------------------------------------------
# M4's refusals. None of them guards against a leak, because M4 fits nothing
# and cannot leak. Each one guards against a number that is internally
# correct and externally meaningless -- Plan 04's four ways to mislead.
# ---------------------------------------------------------------------------


#: The assumptions a scenario must state for itself. None of them has a
#: silent default: a bed count nobody chose is still a claim about a ward.
REQUIRED_ASSUMPTIONS: tuple[str, ...] = (
    "arrivals_per_day",
    "beds",
    "patient_mix",
    "service_times",
    "seed",
    "runs",
)


def assert_scenario_is_complete(stated: Iterable[str]) -> None:
    """Rung 1: a result detached from its assumptions is half a finding."""
    missing = [name for name in REQUIRED_ASSUMPTIONS if name not in set(stated)]
    if missing:
        raise ScenarioError(
            f"scenario leaves {', '.join(missing)} unstated; every one of "
            f"{len(REQUIRED_ASSUMPTIONS)} assumptions is named by the scenario that uses it, "
            "because a figure without them is a claim about a hospital"
        )


def assert_service_times_carry_spread(source: str) -> None:
    """Rung 3: the point estimate smuggled back in.

    The most damaging thing a later reader can do with this code is pass M3's
    estimates straight in as service times. It runs, it is faster, it looks
    tidier, and it under-counts a 20-bed unit by six beds. Refused by name.
    """
    if source not in SERVICE_TIME_SOURCES:
        raise ScenarioError(
            f"service_times {source!r} is not one of the {len(SERVICE_TIME_SOURCES)} "
            "the contract declares; a new source is an addition to that list"
        )
    if source == SPREADLESS_SERVICE_TIMES:
        raise ScenarioError(
            f"service_times {source!r} has no spread attached; measured at 13.81 beds "
            "against the cohort's 19.88 under the same arrivals. Use "
            f"{HEADLINE_SERVICE_TIMES!r}, or publish both side by side"
        )


def assert_runs_are_enough(runs: int) -> None:
    """Rung 2, the first half: one run is a draw, not an answer."""
    if runs < MIN_RUNS:
        raise ScenarioError(
            f"runs is {runs}; a scenario needs at least {MIN_RUNS} for the standard error "
            "of mean occupancy to fall below a tenth of a bed (one run's spread is 0.70)"
        )


def assert_warm_up_is_enough(warm_up_days: int) -> None:
    """An initially empty unit reported as if it were a steady one."""
    if warm_up_days < SETTLING_DAYS:
        raise ScenarioError(
            f"warm_up_days is {warm_up_days}; occupancy has not settled by then "
            f"(measured: within 2% from day {SETTLING_DAYS} onwards), so the figure would be "
            "the consequence of starting empty"
        )


def assert_figure_names_its_scenario(figure: Mapping[str, object]) -> None:
    """Rung 1 again, at the point the number is written down."""
    if "scenario" not in figure:
        raise ScenarioError(
            "occupancy figure written without a scenario; every number in this report "
            "names the assumptions it came from"
        )


def assert_interval_carries_its_sensitivity(figure: Mapping[str, object]) -> None:
    """Rung 2: repetitions mistaken for confidence.

    Two hundred runs give a tight interval, and the tightness is real -- about
    the draws. The arrival assumption is twenty times larger, so the two are
    published together or not at all.
    """
    if "standard_error_beds" in figure and "arrival_sensitivity_beds" not in figure:
        raise ScenarioError(
            "interval reported without the sensitivity beside it; Monte Carlo spread is "
            "a fact about the draws, and the arrival assumption is worth twenty times more"
        )


def assert_not_a_forecast(text: str) -> None:
    """Rung 4: the word itself, which is likelier in a slide than in code."""
    lowered = text.lower()
    for word in FORECAST_WORDS:
        if word in lowered:
            raise ProtocolError(
                f"this report describes itself with {word!r}; the permitted output is "
                f"{CONTRACT.permitted_output!r}"
            )


def assert_hour_profile_is_measured(profile: Sequence[float] | None, *, name: str) -> None:
    """D4: the profile is read from the cohort or it is not used at all."""
    if name not in HOUR_PROFILES:
        raise ScenarioError(f"hour_profile {name!r} is not one of {HOUR_PROFILES}")
    if name == "flat":
        return
    if profile is None or len(profile) != HOURS_PER_DAY:
        raise ScenarioError(
            f"hour_profile is {name!r} but no {HOURS_PER_DAY}-hour profile was supplied; "
            "it is read from the cohort's own admission times, never invented"
        )
    total = sum(profile)
    if abs(total - 1.0) > 1e-9:
        raise ScenarioError(f"hour profile sums to {total!r}, not 1.0")


def assert_mix_is_declared(mix: str) -> None:
    if mix not in PATIENT_MIXES:
        raise ScenarioError(
            f"patient_mix {mix!r} is not one of the {len(PATIENT_MIXES)} the contract names"
        )
