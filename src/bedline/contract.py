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


def utc_now_iso() -> str:
    return _dt.datetime.now(_dt.UTC).replace(microsecond=0).isoformat()
