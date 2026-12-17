"""Three commands: fetch the snapshot, rebuild the audit, build the features."""

from __future__ import annotations

import argparse
import sys

from bedline import audit, coverage, snapshot
from bedline.contract import ContractError


def _cmd_snapshot(args: argparse.Namespace) -> int:
    if args.verify_only:
        manifest = snapshot.verify()
        print(f"snapshot {manifest.snapshot_id}: {len(manifest.files)} files verified")
        for record in manifest.files:
            print(f"  {record.name:28s} {record.bytes:>10,}  {record.sha256[:16]}…")
        return 0
    manifest = snapshot.fetch(force=args.force)
    print(
        f"snapshot {manifest.snapshot_id}: {len(manifest.files)} of "
        f"{len(manifest.files)} files matched the checksums PhysioNet publishes"
    )
    for record in manifest.files:
        print(f"  {record.name:28s} {record.bytes:>10,}  {record.sha256[:16]}…")
    print(f"\n{manifest.citation}\nLicence: {manifest.licence}")
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    report = audit.build_report()
    if not args.dry_run:
        path = audit.write_report(report)
        print(f"wrote {path.relative_to(audit.REPO_ROOT)}\n")

    print("Gate ladder")
    print(f"  {'':3s} {'rule':<48s} {'remaining':>9} {'removed':>8} {'alone':>6}")
    for row in report["gate_ladder"]:
        print(
            f"  {row['id']:3s} {row['rule']:<48.48s} {row['remaining']:>9,} "
            f"{row['removed_in_order']:>8,} {row['fails_alone']:>6,}"
        )
    cohort = report["cohort"]
    label = report["label"]
    base = report["median_baseline"]
    print(
        f"\nCohort  {cohort['stays']:,} stays · {cohort['patients']:,} patients · "
        f"{cohort['hospitals']} hospitals"
    )
    print(
        f"        {cohort['patients_with_more_than_one_stay']:,} patients hold more than "
        f"one stay (max {cohort['max_stays_for_one_patient']}) — this is why the split "
        "key is the patient"
    )
    print(
        f"        exit: {cohort['exit_alive']:,} alive · {cohort['exit_died_in_unit']} died in unit"
    )
    print(
        f"Label   median {label['median_days']:.2f} d · mean {label['mean_days']:.2f} · "
        f"p90 {label['p90_days']:.2f} · max {label['max_days']:.2f}"
    )
    print(
        f"Baseline  predict {base['prediction_days']:.2f} d for everyone → "
        f"MAE {base['mean_absolute_error_days']:.2f} d  (the bar M3 must beat)"
    )
    return 0


def _cmd_features(args: argparse.Namespace) -> int:
    report = coverage.build_report()
    if not args.dry_run:
        path = coverage.write_report(report)
        print(f"wrote {path.relative_to(coverage.snapshot.REPO_ROOT)}")
        print(f"wrote {_rel('data/features/features.parquet')}")
        print(f"wrote {_rel('data/features/labels.parquet')}")
        print(f"wrote {_rel('data/features/folds.csv')}\n")

    table = report["feature_table"]
    window = report["window"]
    print(f"Feature table  {table['rows']:,} rows × {table['columns']} columns, nothing fitted")
    blocks = table["blocks"]
    print(
        f"               {blocks['admission']} admission · {blocks['laboratory']} laboratory · "
        f"{blocks['vital']} vital · {blocks['device']} device · {blocks['intensity']} intensity"
    )
    print(
        f"Window         every value from minute {window['earliest_lab_used']} to "
        f"{window['latest_lab_used']}, the closed interval "
        f"[{window['start_minute']}, {window['end_minute']}]"
    )

    shape = report["cell_shape"]
    print(
        f"\nLab cells      {shape['stay_and_test_pairs']:,} stay-and-test pairs; "
        f"{shape['pairs_with_one_result']:,} hold one result "
        f"({shape['share_with_one_result']}%) — why there is no slope here"
    )
    vitals = report["vital_coverage"]
    hr = vitals["heartrate_readings_per_stay"]
    print(
        f"Monitor        heart rate on {100 * vitals['heartrate_coverage']:.1f}% of stays, "
        f"median {hr['median_readings']:.0f} readings in the first day — why there is one there"
    )

    missing = report["missingness"]
    print(
        f"Blanks         {missing['columns_with_blanks']} of {table['columns']} columns hold "
        f"one; {missing['rows_with_no_blank_at_all']:,} rows have none. "
        "M2 fills nothing (D8)."
    )

    folds = report["splits"]
    hold = folds["hospital_holdout"]
    print(
        f"\nFolds          {folds['folds']} grouped by {folds['grouped_by']}, seed "
        f"{folds['seed']}: {folds['stays_per_fold']} stays"
    )
    print(
        f"Held-out sites {hold['hospitals_held_out']} of {hold['hospitals_total']} hospitals, "
        f"{hold['stays_held_out']:,} stays ({hold['share_of_cohort']}%); "
        f"{hold['stays_returned_to_training']} stays returned to training because "
        f"{hold['patients_removed_from_holdout']} patients were seen at two hospitals"
    )
    return 0


def _rel(path: str) -> str:
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bedline", description="Remaining ICU stay at hour 24. Nothing is fitted before M3."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    snap = sub.add_parser("snapshot", help="fetch and verify the eICU-CRD demo")
    snap.add_argument("--force", action="store_true", help="re-download files already present")
    snap.add_argument(
        "--verify-only", action="store_true", help="hash what is on disk, download nothing"
    )
    snap.set_defaults(func=_cmd_snapshot)

    aud = sub.add_parser("audit", help="rebuild reports/cohort-audit.json")
    aud.add_argument("--dry-run", action="store_true", help="print, do not write the report")
    aud.set_defaults(func=_cmd_audit)

    feat = sub.add_parser("features", help="build the feature table, the labels and the folds")
    feat.add_argument("--dry-run", action="store_true", help="print, write nothing")
    feat.set_defaults(func=_cmd_features)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ContractError as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
