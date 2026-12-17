"""The median baseline, and the order statistics the audit publishes.

Plan 01, decision D11. A median and a mean absolute error are counts, not a
fitted model, so computing them does not break M1's "fits nothing" rule. They
are published now, before any model exists, so that M3's comparison is a
prediction made in advance rather than a reaction to a disappointing number.

Percentiles are the nearest-rank kind: the p-th percentile of n sorted values
is the ceil(p * n)-th smallest. The definition is declared because it is a
choice -- different conventions disagree in the second decimal, which is
enough to make a figure in prose drift away from the figure in the data.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from bedline.contract import ProtocolError, assert_headline_metric


def percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile: the ceil(p * n)-th smallest value."""
    if not values:
        raise ProtocolError("percentile of an empty cohort is not defined")
    if not 0 < p <= 1:
        raise ProtocolError(f"percentile p must be in (0, 1], got {p!r}")
    ordered = sorted(values)
    rank = max(1, math.ceil(p * len(ordered)))
    return ordered[rank - 1]


def mean_absolute_error(values: Sequence[float], prediction: float) -> float:
    """Average size of the mistakes when one number is predicted for everyone."""
    if not values:
        raise ProtocolError("mean absolute error of an empty cohort is not defined")
    return statistics.fmean(abs(value - prediction) for value in values)


@dataclass(frozen=True)
class Baseline:
    """Predict the cohort median remaining stay for every patient."""

    prediction_days: float
    mean_absolute_error_days: float
    stays: int

    def as_dict(self) -> dict[str, float | int]:
        return {
            "method": "median remaining stay for every stay",
            "prediction_days": round(self.prediction_days, 4),
            "mean_absolute_error_days": round(self.mean_absolute_error_days, 4),
            "stays": self.stays,
        }


def median_baseline(remaining_stay_days: Sequence[float]) -> Baseline:
    assert_headline_metric("mean_absolute_error_days")
    prediction = statistics.median(remaining_stay_days)
    return Baseline(
        prediction_days=prediction,
        mean_absolute_error_days=mean_absolute_error(remaining_stay_days, prediction),
        stays=len(remaining_stay_days),
    )


def label_shape(remaining_stay_days: Sequence[float]) -> dict[str, float | int]:
    """Order statistics for the label. Nothing here is fitted."""
    values = sorted(remaining_stay_days)
    over_a_week = sum(1 for value in values if value > 7)
    return {
        "stays": len(values),
        "min_days": round(values[0], 4),
        "median_days": round(statistics.median(values), 4),
        "mean_days": round(statistics.fmean(values), 4),
        "p75_days": round(percentile(values, 0.75), 4),
        "p90_days": round(percentile(values, 0.90), 4),
        "p95_days": round(percentile(values, 0.95), 4),
        "max_days": round(values[-1], 4),
        "over_a_further_week": over_a_week,
        "over_a_further_week_share": round(100 * over_a_week / len(values), 2),
    }
