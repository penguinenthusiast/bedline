"""Draw the evaluation folds, and write them down.

Plan 02, decision D7. Two divisions:

  * five folds grouped by patient -- the split M1 wrote into the contract, and
    the one every figure M3 reports comes from;
  * a hospital-held-out split -- a second, stricter exam on sites the model has
    never seen.

The folds are written to a committed CSV rather than recomputed on demand. A
different shuffle would quietly change every number M3 reports, so which patient
landed in which fold is a result, not an implementation detail. M1 made the same
argument about the snapshot manifest.

Nothing here is fitted. Assigning rows to folds looks at the patient, the
hospital and a fixed seed, and never at the label.
"""

from __future__ import annotations

import csv
import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from bedline import snapshot
from bedline.contract import (
    FOLD_SEED,
    HOSPITAL_HOLDOUT_SHARE,
    N_FOLDS,
    SPLIT_KEY,
    CohortError,
    assert_no_patient_overlap,
)

FOLDS_PATH = snapshot.REPO_ROOT / "data" / "features" / "folds.csv"
FIELDNAMES = ("patientunitstayid", "uniquepid", "hospitalid", "fold", "hospital_heldout")


@dataclass(frozen=True)
class Stay:
    stay_id: str
    patient: str
    hospital: str


def read_cohort(con: duckdb.DuckDBPyConnection) -> list[Stay]:
    rows = con.execute(
        "SELECT stay_id, split_key, hospital_id FROM cohort ORDER BY CAST(stay_id AS BIGINT)"
    ).fetchall()
    return [Stay(str(s), str(p), str(h)) for s, p, h in rows]


def patient_folds(
    stays: list[Stay], *, folds: int = N_FOLDS, seed: int = FOLD_SEED
) -> dict[str, int]:
    """Assign each patient to a fold, keeping the folds even by stay count.

    Patients are shuffled with a fixed seed so that ties are not resolved
    alphabetically, then placed largest-first into whichever fold currently
    holds the fewest stays. Deterministic given the seed, and even enough on
    this cohort that no fold needs special pleading.
    """
    by_patient: dict[str, int] = Counter(stay.patient for stay in stays)
    order = sorted(by_patient)
    random.Random(seed).shuffle(order)
    order.sort(key=lambda patient: -by_patient[patient])

    load = [0] * folds
    assignment: dict[str, int] = {}
    for patient in order:
        target = min(range(folds), key=lambda index: (load[index], index))
        assignment[patient] = target
        load[target] += by_patient[patient]
    return assignment


def hospital_holdout(
    stays: list[Stay], *, share: float = HOSPITAL_HOLDOUT_SHARE, seed: int = FOLD_SEED
) -> tuple[set[str], set[str]]:
    """Choose hospitals to hold out, and name the patients that straddle two.

    A patient seen at two hospitals would otherwise appear on both sides of
    this exam, which is the very thing it exists to prevent. They are removed
    from the held-out side and counted, rather than waved away as negligible.
    """
    counts: dict[str, int] = Counter(stay.hospital for stay in stays)
    order = sorted(counts)
    random.Random(seed).shuffle(order)

    target = share * len(stays)
    held: set[str] = set()
    running = 0
    for hospital in order:
        if running >= target:
            break
        held.add(hospital)
        running += counts[hospital]

    hospitals_per_patient: dict[str, set[str]] = defaultdict(set)
    for stay in stays:
        hospitals_per_patient[stay.patient].add(stay.hospital)
    straddling = {p for p, hospitals in hospitals_per_patient.items() if len(hospitals) > 1}
    return held, straddling


def assign(stays: list[Stay]) -> list[dict[str, Any]]:
    folds = patient_folds(stays)
    held, straddling = hospital_holdout(stays)
    return [
        {
            "patientunitstayid": stay.stay_id,
            "uniquepid": stay.patient,
            "hospitalid": stay.hospital,
            "fold": folds[stay.patient],
            # A straddling patient never lands on the held-out side.
            "hospital_heldout": stay.hospital in held and stay.patient not in straddling,
        }
        for stay in stays
    ]


def write(rows: list[dict[str, Any]], path: Path = FOLDS_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
        writer.writeheader()
        for row in sorted(rows, key=lambda r: int(r["patientunitstayid"])):
            writer.writerow({**row, "hospital_heldout": str(row["hospital_heldout"]).lower()})
    return path


def read(path: Path = FOLDS_PATH) -> list[dict[str, str]]:
    if not path.exists():
        raise CohortError(
            f"no fold file at {path}. Run `uv run bedline features` to draw the folds."
        )
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def check(rows: list[dict[str, Any]], *, expected_stays: int) -> dict[str, Any]:
    """Read the folds back and prove them, rather than trusting the code above.

    The assertion M1 wrote and tested on invented data runs here for the first
    time on real folds.
    """
    stay_ids = [row["patientunitstayid"] for row in rows]
    if len(set(stay_ids)) != len(stay_ids):
        raise CohortError("a stay appears more than once in the fold file")
    if len(stay_ids) != expected_stays:
        raise CohortError(
            f"the fold file holds {len(stay_ids)} stays; the cohort holds {expected_stays}"
        )

    members: dict[int, set[str]] = defaultdict(set)
    for row in rows:
        members[int(row["fold"])].add(row["uniquepid"])
    if sorted(members) != list(range(N_FOLDS)):
        raise CohortError(f"expected folds 0 to {N_FOLDS - 1}, found {sorted(members)}")
    for fold in sorted(members):
        rest: set[str] = set()
        for other, patients in members.items():
            if other != fold:
                rest |= patients
        assert_no_patient_overlap(rest, members[fold])

    heldout = [row for row in rows if str(row["hospital_heldout"]).lower() == "true"]
    heldout_patients = {row["uniquepid"] for row in heldout}
    train_patients = {
        row["uniquepid"] for row in rows if str(row["hospital_heldout"]).lower() != "true"
    }
    assert_no_patient_overlap(train_patients, heldout_patients)

    sizes = Counter(int(row["fold"]) for row in rows)
    straddling_cohort_wide = {
        patient for patient, hospitals in _hospitals_per_patient(rows).items() if len(hospitals) > 1
    }
    patients_per_fold = {fold: len(patients) for fold, patients in members.items()}
    held_hospitals = {row["hospitalid"] for row in heldout}
    return {
        "folds": N_FOLDS,
        "seed": FOLD_SEED,
        "grouped_by": SPLIT_KEY,
        "stays_per_fold": [sizes[fold] for fold in range(N_FOLDS)],
        # What a fitted step in M3 is allowed to see: everything but one fold.
        "stays_per_training_fold": [len(rows) - sizes[fold] for fold in range(N_FOLDS)],
        "patients_per_fold": [patients_per_fold[fold] for fold in range(N_FOLDS)],
        "hospital_holdout": {
            "hospitals_held_out": len(held_hospitals),
            "hospitals_total": len({row["hospitalid"] for row in rows}),
            # Three numbers, because the difference between them is the point:
            # the chosen hospitals hold this many stays, and the ones belonging
            # to a patient also seen elsewhere are returned to the training side.
            "stays_in_held_hospitals": sum(
                1 for row in rows if row["hospitalid"] in held_hospitals
            ),
            "stays_held_out": len(heldout),
            "stays_returned_to_training": sum(
                1
                for row in rows
                if row["hospitalid"] in held_hospitals
                and str(row["hospital_heldout"]).lower() != "true"
            ),
            "share_of_cohort": round(100 * len(heldout) / len(rows), 1),
            "patients_at_more_than_one_hospital": len(straddling_cohort_wide),
            "patients_removed_from_holdout": len(
                {
                    row["uniquepid"]
                    for row in rows
                    if row["hospitalid"] in held_hospitals
                    and str(row["hospital_heldout"]).lower() != "true"
                }
            ),
        },
    }


def _hospitals_per_patient(rows: list[dict[str, Any]]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        out[row["uniquepid"]].add(row["hospitalid"])
    return out
