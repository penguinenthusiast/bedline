"""The six eligibility gates, in Python.

sql/01_gates.sql states the same six rules in SQL. Decision D8 requires the
two to agree gate by gate, and tests/test_gates.py asserts it. Writing the
rules twice looks like duplication; it is a cheap independent check that the
contract was unambiguous enough to translate the same way twice.

Every gate is reported twice over: how many stays it removes when applied in
order, and how many it would remove applied alone to the whole table. The two
columns disagree, and the disagreement is the point -- a gate standing behind
an earlier one has never actually run, and reported only in sequence it is
indistinguishable from a gate with nothing to catch.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from bedline.contract import (
    PREDICTION_MINUTE,
    WINDOW_END_MINUTE,
    WINDOW_START_MINUTE,
    as_offset,
    in_window,
    is_eligible_duration,
    parse_age,
)

Row = dict[str, str]


@dataclass(frozen=True)
class Gate:
    id: str
    rule: str
    #: Takes a row and the set of stay ids with at least one in-window lab.
    passes: Callable[[Row, frozenset[str]], bool]


def _g1(row: Row, _labs: frozenset[str]) -> bool:
    return bool(str(row.get("patientunitstayid", "")).strip())


def _g2(row: Row, _labs: frozenset[str]) -> bool:
    value = as_offset(row.get("unitdischargeoffset"))
    return value is not None and value > 0


def _g3(row: Row, _labs: frozenset[str]) -> bool:
    return is_eligible_duration(row.get("unitdischargeoffset"))


def _g4(row: Row, _labs: frozenset[str]) -> bool:
    return bool(str(row.get("unitdischargestatus", "")).strip())


def _g5(row: Row, _labs: frozenset[str]) -> bool:
    years, capped = parse_age(row.get("age"))
    return years is not None or capped


def _g6(row: Row, labs: frozenset[str]) -> bool:
    return str(row.get("patientunitstayid", "")).strip() in labs


GATES: tuple[Gate, ...] = (
    Gate("G1", "Row present in patient", _g1),
    Gate("G2", "unitdischargeoffset recorded and greater than 0", _g2),
    Gate("G3", f"Still in the unit at minute {PREDICTION_MINUTE}", _g3),
    Gate("G4", "unitdischargestatus recorded", _g4),
    Gate("G5", "Age recorded", _g5),
    Gate(
        "G6",
        f"At least one lab result inside [{WINDOW_START_MINUTE}, {WINDOW_END_MINUTE}]",
        _g6,
    ),
)


@dataclass(frozen=True)
class Rung:
    id: str
    rule: str
    remaining: int
    removed_in_order: int
    fails_alone: int


def stays_with_in_window_lab(lab_rows: Iterable[Row]) -> frozenset[str]:
    """Stay ids holding at least one lab result inside the feature window.

    Negative offsets do not count: D6 excludes measurements taken before the
    patient entered the unit, and `in_window` enforces the closed interval.
    """
    found: set[str] = set()
    for row in lab_rows:
        if in_window(row.get("labresultoffset")):
            found.add(str(row.get("patientunitstayid", "")).strip())
    return frozenset(found)


def ladder(patient_rows: Sequence[Row], labs: frozenset[str]) -> list[Rung]:
    """Run the gates in order, and each one alone, over the whole table."""
    surviving = list(patient_rows)
    total = len(surviving)
    rungs: list[Rung] = []
    for gate in GATES:
        before = len(surviving)
        surviving = [row for row in surviving if gate.passes(row, labs)]
        alone = sum(1 for row in patient_rows if not gate.passes(row, labs))
        rungs.append(
            Rung(
                id=gate.id,
                rule=gate.rule,
                remaining=len(surviving),
                removed_in_order=before - len(surviving),
                fails_alone=alone,
            )
        )
    assert len(patient_rows) == total  # the input is never mutated
    return rungs


def cohort(patient_rows: Sequence[Row], labs: frozenset[str]) -> list[Row]:
    """The stays that pass all six gates, in table order."""
    surviving = list(patient_rows)
    for gate in GATES:
        surviving = [row for row in surviving if gate.passes(row, labs)]
    return surviving
