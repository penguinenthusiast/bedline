"""Score the model, decompose the score, and write reports/model-audit.json.

Milestone 3. Every figure Plan 03 states, and every figure the README will
state about M3, is computed here and read back out of the report by
tests/test_reported_figures.py.

The shape of this module follows decision D5, which is the most consequential
one on the page: the slice table is the headline and the single number lives
inside it. "1.84 against 1.92" is true and misleading. "Worse than the baseline
for 93% of patients, better by a day and a half for the 7% that run long" is
the same data and the actual finding. So `fold_predictions` produces one
prediction per stay and everything after it is a decomposition -- by length of
stay, by exit mode, by hospital, by feature block -- published whether or not
it flatters the model.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray
from sklearn.inspection import permutation_importance
from sklearn.metrics import roc_auc_score

from bedline import baseline as baseline_module
from bedline import conformal, features, model, snapshot
from bedline.contract import (
    BOOTSTRAP_DRAWS,
    CALIBRATION_SEED,
    BOOTSTRAP_SEED,
    CONFORMAL_LEVELS,
    HEADLINE_VARIANT,
    LABEL_TRANSFORM,
    MODEL_SEED,
    N_FOLDS,
    SLICE_PERCENTILES,
    TAIL_THRESHOLD_DAYS,
    VARIANTS,
    CONTRACT,
    assert_headline_metric,
    assert_headline_variant,
    assert_predictions_cover_cohort,
    assert_slices_partition,
    model_feature_count,
    utc_now_iso,
)

REPORT_PATH = snapshot.REPO_ROOT / "reports" / "model-audit.json"

#: D10. Committed, so every figure in the slice table can be re-derived by a
#: reader without refitting anything or installing scikit-learn at all.
PREDICTIONS_PATH = features.FEATURE_DIR / "predictions.csv"

PREDICTION_FIELDS = (
    "patientunitstayid",
    "fold",
    "truth_days",
    "baseline_days",
    "predicted_days",
    "low_80",
    "high_80",
    "low_90",
    "high_90",
)

#: How many times a column is shuffled when its importance is measured. Twelve
#: is enough for the ordering to be stable on this cohort and cheap enough to
#: run inside the audit rather than in a notebook nobody reruns.
PERMUTATION_REPEATS = 12

#: Figures published in an earlier revision of a plan and since recomputed.
#: M1 and M2 keep the same list for the same reason: a correction belongs on
#: the record, not quietly overwritten.
SUPERSEDED_FIGURES: tuple[dict[str, str], ...] = (
    {
        "figure": "398, 399, 160",
        "where": "Plan 03, revision 1: stays in the second quarter, third quarter and longest tenth",
        "corrected_to": "399, 399, 159",
        "why": (
            "The probe cut the slices with numpy's percentile, which interpolates between "
            "neighbouring values. M1 declared the nearest-rank convention and corrected two "
            "published figures to it, so the committed code uses baseline.percentile and the "
            "cuts now land on the quartiles the cohort audit states (2.8174 and 5.7035 rather "
            "than 2.8146 and 5.7018). Three stays move between neighbouring slices."
        ),
    },
    {
        "figure": "0.69, 0.76, 2.71, 3.80, 10.21, 8.80, 8.76",
        "where": "Plan 03, revision 1: the slice table's errors and median truths",
        "corrected_to": "0.70, 0.77, 2.72, 3.81, 10.25, 8.84, 8.77",
        "why": "The same three stays, scored in their new slices. No verdict changes.",
    },
    {
        "figure": "80.2%, 4.55 d, 14.2%, 90.3%, 6.27 d, 28.3%",
        "where": "Plan 03, revision 1: split-conformal coverage, width and tail coverage",
        "corrected_to": "80.6%, 4.57 d, 13.3%, 90.0%, 6.18 d, 29.2%",
        "why": (
            "The committed code moves the calibration seed with the fold. The probe used one "
            "seed for all five, which shuffles the patients into the same order every time and "
            "makes very nearly the same people the calibration set in each fold -- one draw "
            "wearing five hats. Both readings keep the promise; this one measures it five "
            "independent times."
        ),
    },
)


def mae(truth: NDArray[np.float64], predicted: NDArray[np.float64]) -> float:
    return float(np.mean(np.abs(truth - predicted)))


# ---------------------------------------------------------------------------
# One pass over the folds. Everything downstream reads its output.
# ---------------------------------------------------------------------------


def fold_predictions(cohort: model.Cohort, variant: str = HEADLINE_VARIANT) -> dict[str, Any]:
    """Predict every stay from the fold that did not train on it.

    One pass, five fits. The baseline is recomputed inside each fold too, not
    taken from M1's whole-cohort figure: comparing a fold-local model against a
    cohort-wide baseline would hand the baseline information the model does not
    have, and the comparison would be worth nothing.
    """
    size = len(cohort)
    predicted = np.full(size, np.nan)
    baseline = np.full(size, np.nan)
    bounds = {level: (np.full(size, np.nan), np.full(size, np.nan)) for level in CONFORMAL_LEVELS}
    per_fold = []

    for fold in range(N_FOLDS):
        test = cohort.fold == fold
        training = ~test
        training_rows = int(training.sum())

        fitted = model.fit(variant, cohort, training, training_fold_rows=training_rows)
        predicted[test] = fitted.predict(cohort.x[test])
        baseline[test] = model.fit(
            "median_baseline", cohort, training, training_fold_rows=training_rows
        ).predict(cohort.x[test])

        # The conformal split comes out of the TRAINING fold, by patient. Both
        # refusals run before anything is fitted on it.
        # The seed moves with the fold. A single seed would shuffle the
        # patients into the same order five times, so very nearly the same
        # people would be the calibration set in every fold and the measured
        # coverage would be one draw wearing five hats.
        split = conformal.split_by_patient(training, cohort.patient, seed=CALIBRATION_SEED + fold)
        conformal.assert_honest(
            cohort.fold[split.calibration],
            fold,
            cohort.patient[split.fitting],
            cohort.patient[split.calibration],
        )
        inner = model.fit(
            variant, cohort, split.fitting, training_fold_rows=int(split.fitting.sum())
        )
        residuals = np.abs(
            np.log1p(cohort.y[split.calibration])
            - inner.predict_transformed(cohort.x[split.calibration])
        )
        centre = inner.predict_transformed(cohort.x[test])
        for level in CONFORMAL_LEVELS:
            width = conformal.quantile_of_residuals(residuals, level)
            low, high = conformal.interval(centre, width, inverse_log=True)
            bounds[level][0][test] = low
            bounds[level][1][test] = high

        per_fold.append(
            {
                "fold": fold,
                "test_stays": int(test.sum()),
                "training_stays": training_rows,
                "fitting_stays": split.sizes[0],
                "calibration_stays": split.sizes[1],
                "baseline_mae": mae(cohort.y[test], baseline[test]),
                "model_mae": mae(cohort.y[test], predicted[test]),
            }
        )

    assert_predictions_cover_cohort(cohort.stay_ids.tolist(), expected_stays=size)
    return {
        "variant": variant,
        "predicted": predicted,
        "baseline": baseline,
        "bounds": bounds,
        "per_fold": per_fold,
    }


def variant_table(cohort: model.Cohort) -> list[dict[str, Any]]:
    """Score all seven variants, not only the one that won (D2, rung 3)."""
    baseline_mae: float | None = None
    rows = []
    for variant in VARIANTS:
        predicted = np.full(len(cohort), np.nan)
        for fold in range(N_FOLDS):
            test = cohort.fold == fold
            training = ~test
            fitted = model.fit(variant, cohort, training, training_fold_rows=int(training.sum()))
            predicted[test] = fitted.predict(cohort.x[test])
        score = mae(cohort.y, predicted)
        if variant == "median_baseline":
            baseline_mae = score
        rows.append(
            {
                "variant": variant,
                "mean_absolute_error_days": round(score, 4),
                "vs_baseline": (
                    "baseline"
                    if variant == "median_baseline"
                    else ("better" if score < (baseline_mae or score) else "worse")
                ),
            }
        )
    return rows


# ---------------------------------------------------------------------------
# The decomposition. D5: this is the headline, not the aggregate.
# ---------------------------------------------------------------------------


def length_slices(
    cohort: model.Cohort, baseline: NDArray[np.float64], predicted: NDArray[np.float64]
) -> dict[str, Any]:
    """Error by how long the stay actually ran, cut at the label's quantiles."""
    # baseline.percentile, not np.percentile: M1 declared the nearest-rank
    # convention and corrected two published figures to it. numpy interpolates
    # between neighbours by default, which would put this table's cuts a
    # fraction of a day away from the quartiles the audit report states.
    values = cohort.y.tolist()
    cuts = [baseline_module.percentile(values, p / 100) for p in SLICE_PERCENTILES]
    names = ("shortest_quarter", "second_quarter", "third_quarter", "p75_to_p90", "longest_tenth")
    edges = [-np.inf, *cuts, np.inf]
    rows = []
    for index, name in enumerate(names):
        low, high = edges[index], edges[index + 1]
        chosen = (cohort.y > low) & (cohort.y <= high) if index else (cohort.y <= high)
        rows.append(
            {
                "slice": name,
                "stays": int(chosen.sum()),
                "median_truth_days": round(float(np.median(cohort.y[chosen])), 2),
                "baseline_mae": round(mae(cohort.y[chosen], baseline[chosen]), 2),
                "model_mae": round(mae(cohort.y[chosen], predicted[chosen]), 2),
            }
        )
    for row in rows:
        row["verdict"] = "model better" if row["model_mae"] < row["baseline_mae"] else "model worse"
    assert_slices_partition(
        [row["stays"] for row in rows], expected_stays=len(cohort), cut="length"
    )
    return {
        "cut_at_percentiles": list(SLICE_PERCENTILES),
        "cut_values_days": [round(c, 4) for c in cuts],
        "slices": rows,
    }


def tail_split(
    cohort: model.Cohort, baseline: NDArray[np.float64], predicted: NDArray[np.float64]
) -> dict[str, Any]:
    """The cut a capacity planner actually makes: more than a further week."""
    tail = cohort.y > TAIL_THRESHOLD_DAYS
    rest = ~tail
    assert_slices_partition(
        [int(tail.sum()), int(rest.sum())], expected_stays=len(cohort), cut="tail"
    )
    return {
        "threshold_days": TAIL_THRESHOLD_DAYS,
        "tail_stays": int(tail.sum()),
        "tail_share": round(100 * float(tail.mean()), 1),
        "tail_baseline_mae": round(mae(cohort.y[tail], baseline[tail]), 2),
        "tail_model_mae": round(mae(cohort.y[tail], predicted[tail]), 2),
        "rest_stays": int(rest.sum()),
        "rest_baseline_mae": round(mae(cohort.y[rest], baseline[rest]), 2),
        "rest_model_mae": round(mae(cohort.y[rest], predicted[rest]), 2),
    }


def other_cuts(
    cohort: model.Cohort, baseline: NDArray[np.float64], predicted: NDArray[np.float64]
) -> list[dict[str, Any]]:
    """Exit mode: the same predictions, cut by how the stay ended."""
    rows = []
    for name, chosen in (
        ("left_the_unit_alive", cohort.exit_mode == "Alive"),
        ("died_in_the_unit", cohort.exit_mode == "Expired"),
    ):
        rows.append(
            {
                "cut": name,
                "stays": int(chosen.sum()),
                "baseline_mae": round(mae(cohort.y[chosen], baseline[chosen]), 2),
                "model_mae": round(mae(cohort.y[chosen], predicted[chosen]), 2),
            }
        )
    return rows


def hospital_holdout(cohort: model.Cohort) -> dict[str, Any]:
    """The stricter exam: fitted without ever seeing these sites.

    This cannot be read off the patient-grouped folds. Those folds hold out a
    patient while other patients from the same hospital stay in training, so a
    model that had quietly learned "this is Hospital 73, and Hospital 73
    discharges quickly" would still score well on them. Here the 36 held-out
    hospitals are removed from the fit entirely, and the baseline is recomputed
    on the training side so the two are judged by the same rule.

    It is the result that would have worried me most had it not held up.
    """
    held = cohort.hospital_heldout
    training = ~held
    fitted = model.fit(HEADLINE_VARIANT, cohort, training, training_fold_rows=int(training.sum()))
    predicted = fitted.predict(cohort.x[held])
    median = model.fit(
        "median_baseline", cohort, training, training_fold_rows=int(training.sum())
    ).predict(cohort.x[held])
    baseline_mae = mae(cohort.y[held], median)
    model_mae = mae(cohort.y[held], predicted)
    return {
        "cut": "held_out_hospitals",
        "fitted_on_stays": int(training.sum()),
        "stays": int(held.sum()),
        "baseline_mae": round(baseline_mae, 2),
        "model_mae": round(model_mae, 2),
        "gain_days": round(baseline_mae - model_mae, 3),
        "note": "the model never saw a stay from these hospitals",
    }


def paired_bootstrap(
    truth: NDArray[np.float64],
    baseline: NDArray[np.float64],
    predicted: NDArray[np.float64],
) -> dict[str, Any]:
    """Is the gain bigger than the noise? Paired, because the stays are shared.

    Resampling the stays and recomputing BOTH errors on the same resample asks
    the only question worth asking: does the difference exclude zero.
    """
    difference = np.abs(truth - baseline) - np.abs(truth - predicted)
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    draws = np.empty(BOOTSTRAP_DRAWS)
    for index in range(BOOTSTRAP_DRAWS):
        sample = rng.integers(0, len(difference), len(difference))
        draws[index] = difference[sample].mean()
    low, high = np.percentile(draws, [2.5, 97.5])
    return {
        "draws": BOOTSTRAP_DRAWS,
        "seed": BOOTSTRAP_SEED,
        "gain_days": round(float(difference.mean()), 4),
        "ci_low_days": round(float(low), 4),
        "ci_high_days": round(float(high), 4),
        "excludes_zero": bool(low > 0),
    }


# ---------------------------------------------------------------------------
# Uncertainty, and whether the claim is true (D4).
# ---------------------------------------------------------------------------


def interval_report(
    cohort: model.Cohort, bounds: dict[float, tuple[NDArray[np.float64], NDArray[np.float64]]]
) -> list[dict[str, Any]]:
    """Measured coverage, median width, and coverage on the long tail.

    The last column is the one that stops this being a celebration. Conformal
    keeps its promise about the average patient by being wide, and a guarantee
    about the average patient is not a guarantee about every patient.
    """
    tail = cohort.y > TAIL_THRESHOLD_DAYS
    rows = []
    for level, (low, high) in sorted(bounds.items()):
        inside = conformal.coverage(low, high, cohort.y)
        rows.append(
            {
                "method": "split_conformal",
                "promised": round(100 * level, 1),
                "delivered": round(100 * float(inside.mean()), 1),
                "median_width_days": round(float(np.median(high - low)), 2),
                "covered_on_the_tail": round(100 * float(inside[tail].mean()), 1),
            }
        )
    return rows


def quantile_interval_report(cohort: model.Cohort, level: float = 0.80) -> dict[str, Any]:
    """The obvious approach, measured and published because it fails.

    Fitting the 10th and 90th percentiles of the label gives intervals that
    should contain the answer 80% of the time. They do not, and on the long
    stays -- where a planner most needs the warning -- they are far worse. An
    interval wrong more often than it claims is worse than no interval, and
    this is the measurement that settled D4 against it.
    """
    from sklearn.ensemble import HistGradientBoostingRegressor

    half = (1.0 - level) / 2.0
    low = np.full(len(cohort), np.nan)
    high = np.full(len(cohort), np.nan)
    for fold in range(N_FOLDS):
        test = cohort.fold == fold
        training = ~test
        for quantile, target in ((half, low), (1.0 - half, high)):
            estimator = HistGradientBoostingRegressor(
                loss="quantile",
                quantile=quantile,
                categorical_features=list(cohort.categorical_indices) or None,
                **model.TREE_PARAMS,
            )
            estimator.fit(cohort.x[training], cohort.y[training])
            target[test] = estimator.predict(cohort.x[test])
    inside = conformal.coverage(low, high, cohort.y)
    tail = cohort.y > TAIL_THRESHOLD_DAYS
    return {
        "method": "quantile_regression",
        "promised": round(100 * level, 1),
        "delivered": round(100 * float(inside.mean()), 1),
        "median_width_days": round(float(np.median(high - low)), 2),
        "covered_on_the_tail": round(100 * float(inside[tail].mean()), 1),
    }


# ---------------------------------------------------------------------------
# What the model is using (D6), and the question it answers better (D8).
# ---------------------------------------------------------------------------


def block_ablation(cohort: model.Cohort) -> list[dict[str, Any]]:
    """What each block of features is worth, refitting without it.

    D6: the device flags M2 built are measured here rather than assumed. The
    answer is about four minutes, it is published, and they stay in the table.
    """
    blocks = cohort.blocks
    name_to_index = {name: index for index, name in enumerate(cohort.columns)}
    everything = np.arange(len(cohort.columns))
    rows = []
    full: float | None = None
    for name, dropped in [("all_blocks", ())] + [(f"without_{b}", c) for b, c in blocks.items()]:
        removed = {name_to_index[c] for c in dropped}
        keep = np.array([i for i in everything if i not in removed])
        predicted = np.full(len(cohort), np.nan)
        for fold in range(N_FOLDS):
            test = cohort.fold == fold
            training = ~test
            fitted = model.fit(
                HEADLINE_VARIANT,
                cohort,
                training,
                training_fold_rows=int(training.sum()),
                columns=keep,
            )
            predicted[test] = fitted.predict(cohort.x[np.ix_(test, keep)])
        score = mae(cohort.y, predicted)
        if full is None:
            full = score
        rows.append(
            {
                "fitted_on": name,
                "columns": int(len(keep)),
                "mean_absolute_error_days": round(score, 4),
                "cost_of_removing_days": round(score - full, 4),
            }
        )
    return rows


def feature_importance(cohort: model.Cohort, top: int = 8) -> list[dict[str, Any]]:
    """Which columns the model leans on, measured by shuffling each in turn.

    Measured on one held-out fold, in the space the model was fitted in. A
    permutation importance is a statement about this model on this fold, not a
    statement about the world, and it is reported as one.
    """
    test = cohort.fold == 0
    training = ~test
    fitted = model.fit(HEADLINE_VARIANT, cohort, training, training_fold_rows=int(training.sum()))
    result = permutation_importance(
        fitted.estimator,
        cohort.x[test],
        np.log1p(cohort.y[test]),
        n_repeats=PERMUTATION_REPEATS,
        random_state=MODEL_SEED,
        scoring="neg_mean_absolute_error",
    )
    order = np.argsort(-result.importances_mean)[:top]
    return [
        {
            "column": cohort.columns[int(index)],
            "drop_in_log_mae": round(float(result.importances_mean[int(index)]), 4),
        }
        for index in order
    ]


def tail_classifier(cohort: model.Cohort) -> dict[str, Any]:
    """D8: the same features, asked the ranking question instead.

    Regression answers "how many days?" badly on the tail -- the errors still
    average more than ten days. "Will this stay exceed a further week?" is a
    different shape of answer, and a capacity planner asks it far more often.
    """
    truth = cohort.y > TAIL_THRESHOLD_DAYS
    scores = np.full(len(cohort), np.nan)
    for fold in range(N_FOLDS):
        test = cohort.fold == fold
        training = ~test
        estimator = model.fit_tail_classifier(
            cohort, training, TAIL_THRESHOLD_DAYS, training_fold_rows=int(training.sum())
        )
        scores[test] = estimator.predict_proba(cohort.x[test])[:, 1]
    positives = int(truth.sum())
    ranked = np.argsort(-scores)[:positives]
    precision = float(truth[ranked].mean())
    base_rate = float(truth.mean())
    return {
        "question": f"will this stay run more than {TAIL_THRESHOLD_DAYS:.0f} further days?",
        "positives": positives,
        "base_rate": round(100 * base_rate, 1),
        "roc_auc": round(float(roc_auc_score(truth, scores)), 3),
        "ranked_top_k": positives,
        "precision_at_k": round(100 * precision, 1),
        "lift_over_base_rate": round(precision / base_rate, 1),
    }


# ---------------------------------------------------------------------------
# The report, and the predictions file every figure in it can be re-derived from.
# ---------------------------------------------------------------------------


def write_predictions(
    cohort: model.Cohort, run: dict[str, Any], path: Path = PREDICTIONS_PATH
) -> Path:
    """D10. 1,595 rows, about 80 KB, committed.

    A reader can check the slice table against this file without refitting
    anything or installing scikit-learn at all. The fitted models are not
    committed: they rebuild from the committed folds and a fixed seed, and a
    pickled estimator is a version-locked binary nobody can read.
    """
    low80, high80 = run["bounds"][CONFORMAL_LEVELS[0]]
    low90, high90 = run["bounds"][CONFORMAL_LEVELS[1]]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=PREDICTION_FIELDS)
        writer.writeheader()
        for index in range(len(cohort)):
            writer.writerow(
                {
                    "patientunitstayid": int(cohort.stay_ids[index]),
                    "fold": int(cohort.fold[index]),
                    "truth_days": f"{cohort.y[index]:.4f}",
                    "baseline_days": f"{run['baseline'][index]:.4f}",
                    "predicted_days": f"{run['predicted'][index]:.4f}",
                    "low_80": f"{low80[index]:.4f}",
                    "high_80": f"{high80[index]:.4f}",
                    "low_90": f"{low90[index]:.4f}",
                    "high_90": f"{high90[index]:.4f}",
                }
            )
    return path


def build_report(cohort: model.Cohort | None = None) -> dict[str, Any]:
    cohort = cohort or model.load()
    assert_headline_metric(CONTRACT.headline_metric)
    assert_headline_variant(HEADLINE_VARIANT)

    run = fold_predictions(cohort)
    predicted = run["predicted"]
    baseline = run["baseline"]
    write_predictions(cohort, run)

    baseline_mae = mae(cohort.y, baseline)
    model_mae = mae(cohort.y, predicted)
    gain = baseline_mae - model_mae
    closer = float(np.mean(np.abs(cohort.y - predicted) < np.abs(cohort.y - baseline)))
    folds_won = sum(1 for f in run["per_fold"] if f["model_mae"] < f["baseline_mae"])

    return {
        "generated_utc": utc_now_iso(),
        "snapshot_id": snapshot.SNAPSHOT_ID,
        "milestone": "M3",
        "fits_anything": True,
        "contract": {
            "headline_metric": CONTRACT.headline_metric,
            "headline_variant": HEADLINE_VARIANT,
            "label_transform": LABEL_TRANSFORM,
            "features_fitted": model_feature_count(),
            "variants_measured": len(VARIANTS),
        },
        "headline": {
            "stays": len(cohort),
            "baseline_mean_absolute_error_days": round(baseline_mae, 4),
            "model_mean_absolute_error_days": round(model_mae, 4),
            "gain_days": round(gain, 4),
            "gain_hours": round(gain * 24, 2),
            "gain_percent": round(100 * gain / baseline_mae, 1),
            "folds_won": folds_won,
            "folds": N_FOLDS,
            "stays_closer_percent": round(100 * closer, 1),
        },
        "bootstrap": paired_bootstrap(cohort.y, baseline, predicted),
        "variants": variant_table(cohort),
        "per_fold": [
            {k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items()}
            for row in run["per_fold"]
        ],
        "length_slices": length_slices(cohort, baseline, predicted),
        "tail": tail_split(cohort, baseline, predicted),
        "other_cuts": other_cuts(cohort, baseline, predicted),
        "hospital_holdout": hospital_holdout(cohort),
        "intervals": [quantile_interval_report(cohort), *interval_report(cohort, run["bounds"])],
        "block_ablation": block_ablation(cohort),
        "feature_importance": feature_importance(cohort),
        "tail_classifier": tail_classifier(cohort),
        "predictions_file": {
            "path": str(PREDICTIONS_PATH.relative_to(snapshot.REPO_ROOT)),
            "rows": len(cohort),
            "committed": True,
        },
        "superseded_figures": list(SUPERSEDED_FIGURES),
    }


def write_report(report: dict[str, Any] | None = None, path: Path = REPORT_PATH) -> Path:
    report = report or build_report()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def load_report(path: Path = REPORT_PATH) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(
            f"no model audit at {path}. Run `uv run bedline model` to build it."
        )
    return json.loads(path.read_text(encoding="utf-8"))
