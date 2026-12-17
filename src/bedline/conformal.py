"""Say how unsure the estimate is, and then measure whether the claim is true.

Plan 03, decision D4. A point estimate is the wrong output for this project:
M4 has to sample how long a bed stays occupied, and a planner reading "2.4
days" deserves to know whether that means "between two and three" or
"somewhere between a few hours and a fortnight".

Split conformal prediction is the whole method, and it is counting rather than
modelling. Fit on part of the training fold, measure how wrong the model was on
the rest of it, and take the error that the required share came in under. The
interval is the prediction plus or minus that number. Nothing is assumed about
the shape of the error distribution, which is why the coverage can be promised
instead of hoped for.

Two things make it easy to get wrong, and both are refused here rather than
remembered:

  * the calibration part must come out of the TRAINING fold. The test fold is
    unused, sitting right there, exactly the right shape -- and calibrating on
    it produces coverage that looks flawless and means nothing, because the
    width was chosen to fit the answers it is about to be marked against;
  * the split is drawn by patient. A patient with two stays whose first lands
    in the fitting part and second in the calibration part makes the residuals
    smaller than they should be, and the interval narrower than it should be.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from bedline.contract import (
    CALIBRATION_SEED,
    CALIBRATION_SHARE,
    ProtocolError,
    assert_calibration_disjoint,
    assert_calibration_outside_test_fold,
)


@dataclass(frozen=True)
class CalibrationSplit:
    """Which rows of a training fold fit the model, and which measure it."""

    fitting: NDArray[np.bool_]
    calibration: NDArray[np.bool_]

    @property
    def sizes(self) -> tuple[int, int]:
        return int(self.fitting.sum()), int(self.calibration.sum())


def split_by_patient(
    training: NDArray[np.bool_],
    patients: NDArray[np.str_],
    *,
    share: float = CALIBRATION_SHARE,
    seed: int = CALIBRATION_SEED,
) -> CalibrationSplit:
    """Cut the training fold into a fitting part and a calibration part.

    By patient, with a seed, so a patient holding two stays lands wholly on one
    side. The result is asserted disjoint before it is returned: the assertion
    is cheap and the failure it catches is invisible.
    """
    if not 0.0 < share < 1.0:
        raise ProtocolError(f"calibration share {share} is not strictly between 0 and 1")

    in_training = np.unique(patients[training])
    order = np.array(sorted(in_training))
    np.random.default_rng(seed).shuffle(order)
    cut = int(round((1.0 - share) * len(order)))
    fitting_patients = set(order[:cut].tolist())
    calibration_patients = set(order[cut:].tolist())

    assert_calibration_disjoint(fitting_patients, calibration_patients)
    is_fitting = np.array([p in fitting_patients for p in patients]) & training
    is_calibration = np.array([p in calibration_patients for p in patients]) & training
    if not is_calibration.any():
        raise ProtocolError("the calibration part is empty; there is nothing to calibrate on")
    return CalibrationSplit(is_fitting, is_calibration)


def quantile_of_residuals(residuals: NDArray[np.float64], level: float) -> float:
    """The conformal quantile: the error that `level` of the calibration met.

    The index is ceil((n + 1) * level) rather than a plain percentile, which is
    the finite-sample correction that makes the coverage guarantee hold rather
    than hold approximately. It is also the nearest-rank convention M1 declared
    for every percentile this project reports, so the two agree.
    """
    if not 0.0 < level < 1.0:
        raise ProtocolError(f"conformal level {level} is not strictly between 0 and 1")
    ordered = np.sort(residuals)
    rank = int(np.ceil((len(ordered) + 1) * level)) - 1
    return float(ordered[min(rank, len(ordered) - 1)])


def interval(
    centre: NDArray[np.float64], width: float, *, inverse_log: bool
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Centre plus or minus the calibrated width, back in days.

    The model is fitted through log1p, so the width is symmetric in log space
    and asymmetric in days -- wider above the estimate than below it, which is
    the right shape for a quantity that cannot go below zero and has a long
    right tail. Clipped at zero because a negative remaining stay is not a
    statement anyone can act on.
    """
    low = centre - width
    high = centre + width
    if inverse_log:
        low, high = np.expm1(low), np.expm1(high)
    return np.maximum(low, 0.0), np.maximum(high, 0.0)


def coverage(
    low: NDArray[np.float64],
    high: NDArray[np.float64],
    truth: NDArray[np.float64],
) -> NDArray[np.bool_]:
    """Did the interval contain the answer? Inclusive at both ends."""
    return (truth >= low) & (truth <= high)


def assert_honest(
    calibration_folds: NDArray[np.int64] | list[int],
    test_fold: int,
    fitting_patients: NDArray[np.str_] | set[str],
    calibration_patients: NDArray[np.str_] | set[str],
) -> None:
    """Both rung-2 refusals in one call, for a caller that wants them together."""
    assert_calibration_outside_test_fold(list(calibration_folds), test_fold)
    assert_calibration_disjoint(fitting_patients, calibration_patients)
