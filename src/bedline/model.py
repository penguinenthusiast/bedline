"""Fit the stay estimate, inside one training fold and never outside it.

Milestone 3, and the first milestone in this project that fits anything. The
module is deliberately small. It turns the committed feature table into arrays,
it fits one named variant on the rows it is handed, and it refuses to be handed
more rows than the training fold it was promised.

Every variant Plan 03 measured is here, not only the one that won. Two of the
seven lose to the median baseline, and keeping them in the code is what makes
the published table a record of what was tried rather than a record of what
worked -- rung 3 of the M3 leak ladder.

Nothing in this module reads the label of a row it is about to predict, and
nothing in it chooses a column by how well that column predicts.
"""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Sequence
from typing import Any, Protocol

import duckdb
import numpy as np
from numpy.typing import NDArray
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

from bedline import features, splits
from bedline.contract import (
    ADMISSION_FEATURES,
    DEVICE_FLAGS,
    INTENSITY_FEATURES,
    LABEL_COLUMN,
    MODEL_SEED,
    STAY_KEY,
    VARIANTS,
    VITAL_FEATURES,
    FeatureError,
    assert_fitted_inside_fold,
    assert_model_feature_count,
)

#: The four columns that hold words rather than numbers. They are fed to the
#: trees as ordered codes with a declared category list, not one-hot columns:
#: HistGradientBoosting splits on them directly.
CATEGORICAL_FEATURES: tuple[str, ...] = (
    "gender",
    "unittype",
    "unitstaytype",
    "unitadmitsource",
)

#: Hyperparameters, fixed before the folds were scored and not tuned against
#: them. On 1,595 rows a search over these would be fitting the folds through
#: a slower loop; the plan says so and D9 declines the tuning surface.
TREE_PARAMS: dict[str, Any] = {
    "max_iter": 300,
    "learning_rate": 0.05,
    "min_samples_leaf": 20,
    "l2_regularization": 1.0,
    "random_state": MODEL_SEED,
}


class Predictor(Protocol):
    def predict(self, x: NDArray[np.float64]) -> NDArray[np.float64]: ...


@dataclass(frozen=True)
class Cohort:
    """The committed feature table, the labels and the folds, as arrays.

    Assembled once and handed around read-only. ``x`` is already numeric: the
    categorical columns hold ordinal codes, and every blank is still a NaN,
    because D7 leaves the filling to whichever variant needs it, inside a fold.
    """

    stay_ids: NDArray[np.int64]
    x: NDArray[np.float64]
    y: NDArray[np.float64]
    fold: NDArray[np.int64]
    patient: NDArray[np.str_]
    hospital_heldout: NDArray[np.bool_]
    exit_mode: NDArray[np.str_]
    columns: tuple[str, ...]
    categorical_indices: tuple[int, ...]
    #: What each code in a categorical column means, for the report.
    vocabularies: dict[str, tuple[str, ...]]

    def __len__(self) -> int:
        return len(self.stay_ids)

    @property
    def blocks(self) -> dict[str, tuple[str, ...]]:
        """The five feature blocks, for the ablation (D6)."""
        admission = set(ADMISSION_FEATURES)
        intensity = set(INTENSITY_FEATURES)
        device = set(DEVICE_FLAGS)
        vital = {c for c in self.columns if c.rsplit("_", 1)[-1] in set(VITAL_FEATURES)}
        return {
            "admission": tuple(c for c in self.columns if c in admission),
            "laboratory": tuple(
                c
                for c in self.columns
                if c not in admission and c not in intensity and c not in device and c not in vital
            ),
            "vital": tuple(c for c in self.columns if c in vital),
            "device": tuple(c for c in self.columns if c in device),
            "intensity": tuple(c for c in self.columns if c in intensity),
        }


def load(con: duckdb.DuckDBPyConnection | None = None) -> Cohort:
    """Read the three committed artefacts and join them into arrays.

    The label lives in its own file (Plan 02), so this join is the only place
    in the project where a feature and its answer sit in the same row -- and it
    happens after the fold assignment, never before it.
    """
    con = con or duckdb.connect()
    rows = con.execute(
        f"""
        SELECT f.*, l.{LABEL_COLUMN} AS label, l.unit_exit AS exit_mode,
               k.fold AS fold, k.uniquepid AS patient,
               k.hospital_heldout AS hospital_heldout
        FROM read_parquet('{features.FEATURES_PATH}') f
        JOIN read_parquet('{features.LABELS_PATH}') l USING ({STAY_KEY})
        JOIN read_csv('{splits.FOLDS_PATH}', header = true, all_varchar = true) k
          ON CAST(k.{STAY_KEY} AS BIGINT) = f.{STAY_KEY}
        ORDER BY f.{STAY_KEY}
        """
    )
    names = [column[0] for column in rows.description]
    table = list(zip(*rows.fetchall())) if rows else []
    if not table:
        raise FeatureError(
            "no rows to model. Run `uv run bedline features` to build the feature table."
        )
    column_of = dict(zip(names, table))

    carried = ("label", "exit_mode", "fold", "patient", "hospital_heldout")
    feature_names = tuple(n for n in names if n != STAY_KEY and n not in carried)
    assert_model_feature_count(len(feature_names))

    size = len(column_of[STAY_KEY])
    x = np.empty((size, len(feature_names)), dtype=float)
    categorical_indices = []
    vocabularies: dict[str, tuple[str, ...]] = {}
    for index, name in enumerate(feature_names):
        raw = column_of[name]
        if name in CATEGORICAL_FEATURES:
            categorical_indices.append(index)
            codes, vocabulary = _encode_categorical(raw)
            vocabularies[name] = vocabulary
            x[:, index] = codes
        else:
            x[:, index] = [np.nan if v is None else float(v) for v in raw]

    return Cohort(
        stay_ids=np.array([int(v) for v in column_of[STAY_KEY]], dtype=np.int64),
        x=x,
        y=np.array([float(v) for v in column_of["label"]], dtype=float),
        fold=np.array([int(v) for v in column_of["fold"]], dtype=np.int64),
        patient=np.array([str(v) for v in column_of["patient"]]),
        hospital_heldout=np.array(
            [str(v).lower() == "true" for v in column_of["hospital_heldout"]], dtype=bool
        ),
        exit_mode=np.array([str(v) for v in column_of["exit_mode"]]),
        columns=feature_names,
        categorical_indices=tuple(categorical_indices),
        vocabularies=vocabularies,
    )


def _encode_categorical(raw: Sequence[object]) -> tuple[list[float], tuple[str, ...]]:
    """Turn a column of words into codes, and say what the codes mean.

    Deliberately not an OrdinalEncoder fitted on the cohort. The codes are the
    positions of the distinct values in sorted order, which is a relabelling:
    it reads no label, computes no statistic, and would be identical if the
    answers were deleted. That is what makes a cohort-wide vocabulary
    acceptable here when a cohort-wide median is not (D7, and rung 1).

    A blank becomes NaN rather than a code of its own, because an unrecorded
    admission source is a missing value and the trees handle those natively.
    unitadmitsource is blank for part of the cohort and this is the line that
    keeps that fact visible to the model instead of inventing a category.
    """
    vocabulary = tuple(sorted({str(v) for v in raw if v is not None and str(v).strip()}))
    position = {value: float(index) for index, value in enumerate(vocabulary)}
    codes = [np.nan if v is None or not str(v).strip() else position[str(v)] for v in raw]
    return codes, vocabulary


# ---------------------------------------------------------------------------
# The variants. Each takes the training rows and returns something that can
# predict; none of them is ever shown a row outside the fold it was handed.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Constant:
    """The baselines: answer the same number to everybody. A count, not a fit."""

    value: float

    def predict(self, x: NDArray[np.float64]) -> NDArray[np.float64]:
        return np.full(len(x), self.value, dtype=float)


@dataclass(frozen=True)
class _Pipeline:
    """A linear model, with the median fill and the scaling it needs.

    Both of those are fitted quantities, and both are fitted here -- on the
    training rows only. That is what makes the ridge variants a worked example
    of rung 1 rather than a footnote about it (D7).
    """

    imputer: SimpleImputer
    scaler: StandardScaler
    estimator: Ridge
    log_label: bool

    def predict(self, x: NDArray[np.float64]) -> NDArray[np.float64]:
        prepared = self.scaler.transform(self.imputer.transform(x))
        out = self.estimator.predict(prepared)
        return np.expm1(out) if self.log_label else out


@dataclass(frozen=True)
class _Trees:
    estimator: HistGradientBoostingRegressor
    log_label: bool

    def predict(self, x: NDArray[np.float64]) -> NDArray[np.float64]:
        out = self.estimator.predict(x)
        return np.expm1(out) if self.log_label else out

    def predict_transformed(self, x: NDArray[np.float64]) -> NDArray[np.float64]:
        """The prediction in the space the model was fitted in.

        Conformal calibration works here, on the residuals of the transformed
        label, because the interval is then symmetric in the space where the
        errors are, not in the space where they are skewed.
        """
        return self.estimator.predict(x)


def fit(
    variant: str,
    cohort: Cohort,
    training: NDArray[np.bool_],
    *,
    training_fold_rows: int | None = None,
    columns: NDArray[np.int64] | None = None,
) -> Predictor:
    """Fit one declared variant on the training rows, and only on those.

    ``training_fold_rows`` is the number of rows the caller believes it is
    handing over. Passing it turns a silent mistake -- a mask that quietly
    covers the whole cohort -- into a LeakageError, which is the assertion M2
    wrote and M3 is the first milestone able to break.
    """
    if variant not in VARIANTS:
        raise FeatureError(f"unknown variant {variant!r}; the contract names {list(VARIANTS)}")
    rows = int(training.sum())
    if training_fold_rows is not None:
        assert_fitted_inside_fold(rows, training_fold_rows)

    index = np.arange(cohort.x.shape[1]) if columns is None else columns
    x = cohort.x[np.ix_(training, index)]
    y = cohort.y[training]
    categorical = [
        position
        for position, column in enumerate(index)
        if int(column) in cohort.categorical_indices
    ]

    if variant == "median_baseline":
        return _Constant(float(np.median(y)))
    if variant == "mean_baseline":
        return _Constant(float(np.mean(y)))
    if variant in ("ridge_raw", "ridge_log"):
        log_label = variant == "ridge_log"
        imputer = SimpleImputer(strategy="median").fit(x)
        scaler = StandardScaler().fit(imputer.transform(x))
        estimator = Ridge(alpha=1.0).fit(
            scaler.transform(imputer.transform(x)), np.log1p(y) if log_label else y
        )
        return _Pipeline(imputer, scaler, estimator, log_label)

    log_label = variant == "gradient_boosting_log"
    loss = "absolute_error" if variant == "gradient_boosting_absolute" else "squared_error"
    estimator = HistGradientBoostingRegressor(
        loss="squared_error" if log_label else loss,
        categorical_features=categorical or None,
        **TREE_PARAMS,
    )
    estimator.fit(x, np.log1p(y) if log_label else y)
    return _Trees(estimator, log_label)


def fit_tail_classifier(
    cohort: Cohort,
    training: NDArray[np.bool_],
    threshold: float,
    *,
    training_fold_rows: int | None = None,
) -> HistGradientBoostingClassifier:
    """D8's secondary question: will this stay run more than a further week?

    The same features, the same fold, the same refusal to see anything outside
    it -- a different shape of answer.
    """
    rows = int(training.sum())
    if training_fold_rows is not None:
        assert_fitted_inside_fold(rows, training_fold_rows)
    estimator = HistGradientBoostingClassifier(
        categorical_features=list(cohort.categorical_indices) or None, **TREE_PARAMS
    )
    estimator.fit(cohort.x[training], cohort.y[training] > threshold)
    return estimator
