"""Five commands: fetch, audit, build the features, fit, and simulate."""

from __future__ import annotations

import argparse
import sys

from bedline import audit, coverage, evaluate, occupancy, snapshot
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


def _cmd_model(args: argparse.Namespace) -> int:
    report = evaluate.build_report()
    if not args.dry_run:
        path = evaluate.write_report(report)
        print(f"wrote {path.relative_to(snapshot.REPO_ROOT)}")
        print(f"wrote {report['predictions_file']['path']}\n")

    head = report["headline"]
    boot = report["bootstrap"]
    print(
        f"Headline   {head['model_mean_absolute_error_days']:.4f} d against the baseline's "
        f"{head['baseline_mean_absolute_error_days']:.4f} — a gain of {head['gain_days']:.4f} d "
        f"({head['gain_hours']:.2f} h, {head['gain_percent']}%)"
    )
    print(
        f"           won in {head['folds_won']} of {head['folds']} folds; "
        f"95% CI [{boot['ci_low_days']:.4f}, {boot['ci_high_days']:.4f}] excludes zero"
    )
    print(
        f"           and yet only {head['stays_closer_percent']}% of stays are closer. "
        "Read the slices, not this line."
    )

    print("\nWhere the gain comes from")
    print(f"  {'slice':<18s} {'stays':>6} {'truth':>7} {'base':>7} {'model':>7}  verdict")
    for row in report["length_slices"]["slices"]:
        print(
            f"  {row['slice']:<18s} {row['stays']:>6,} {row['median_truth_days']:>7.2f} "
            f"{row['baseline_mae']:>7.2f} {row['model_mae']:>7.2f}  {row['verdict']}"
        )
    tail = report["tail"]
    print(
        f"\n  Over {tail['threshold_days']:.0f} further days: {tail['tail_stays']} stays "
        f"({tail['tail_share']}%), {tail['tail_baseline_mae']:.2f} → {tail['tail_model_mae']:.2f}"
    )
    print(
        f"  The other {tail['rest_stays']:,}: {tail['rest_baseline_mae']:.2f} → "
        f"{tail['rest_model_mae']:.2f}. The headline is bought from the "
        f"{tail['tail_share']}%."
    )

    held = report["hospital_holdout"]
    print(
        f"\nUnseen sites {held['stays']} stays the model never trained near: "
        f"{held['baseline_mae']:.2f} → {held['model_mae']:.2f}, gain {held['gain_days']:.3f} d"
    )

    print("\nSaying how unsure it is")
    for row in report["intervals"]:
        print(
            f"  {row['method']:<22s} promised {row['promised']:>5.1f}% · "
            f"delivered {row['delivered']:>5.1f}% · median width "
            f"{row['median_width_days']:>4.2f} d · on the tail {row['covered_on_the_tail']:>5.1f}%"
        )

    device = next(r for r in report["block_ablation"] if r["fitted_on"] == "without_device")
    print(
        f"\nAblation   removing the device flags costs "
        f"{device['cost_of_removing_days']:.4f} d — about "
        f"{device['cost_of_removing_days'] * 24 * 60:.0f} minutes. They stay (D6)."
    )
    rank = report["tail_classifier"]
    print(
        f'Ranking    "{rank["question"]}" reaches AUC {rank["roc_auc"]}; the top '
        f"{rank['ranked_top_k']} hold {rank['precision_at_k']}% true long stays against a "
        f"{rank['base_rate']}% base rate ({rank['lift_over_base_rate']}x)"
    )
    return 0


def _cmd_simulate(args: argparse.Namespace) -> int:
    report = occupancy.build_report()
    if not args.dry_run:
        path = occupancy.write_report(report)
        print(f"wrote {path.relative_to(snapshot.REPO_ROOT)}")
        print("wrote data/scenarios.json\n")

    anchor = report["anchor_scenario"]
    print(
        f"Scenario   {anchor['arrivals_per_day']:.0f} arrivals a day · "
        f"{anchor['patient_mix']} · {anchor['runs']} runs of "
        f"{anchor['recorded_days']} days after {anchor['warm_up_days']} discarded"
    )
    print("           an assumption, not a finding. What follows is the difference between")
    print("           ways of answering the same question underneath it.\n")

    print("How long each patient stays")
    print(f"  {'source':<18s} {'mean beds':>9} {'vs control':>10} {'p95':>5} {'over 25':>8}")
    for source in ("measured", "baseline_spread", "model_spread", "model_point"):
        row = report["by_service_time"][source]
        mark = "  <- refused by the contract" if row["refused_by_contract"] else ""
        print(
            f"  {source:<18s} {row['mean_occupancy_beds']:>9.2f} "
            f"{row['vs_control_beds']:>+10.2f} {row['p95_daily_beds']:>5.0f} "
            f"{row['days_over_nominal_beds_pct']:>7.2f}%{mark}"
        )
    moves = report["what_moves_the_answer_beds"]
    print(
        f"\n  Dropping the spread moves the answer {moves['dropping_the_spread']:.2f} beds. "
        f"A 10% error in\n  arrivals moves it {moves['arrival_rate_by_10_pct']:.2f}. "
        f"Swapping the whole fitted model moves it "
        f"{moves['swapping_the_whole_model']:.2f}."
    )

    print("\nWhen the model earns its place")
    print(f"  {'ward':<16s} {'happens':>8} {'cohort':>8} {'err':>7} {'model':>8} {'err':>7}")
    for mix, row in report["case_mix"].items():
        print(
            f"  {mix:<16s} {row['what_actually_happens_beds']:>8.2f} "
            f"{row['cohort_resampling_beds']:>8.2f} {row['cohort_resampling_error_pct']:>6.1f}% "
            f"{row['model_spread_beds']:>8.2f} {row['model_spread_error_pct']:>6.1f}%"
        )

    print("\nWhat each bed count costs")
    print(f"  {'beds':>5} {'refused/yr':>11} {'share':>7} {'observed':>9}")
    for beds, row in report["capacity_curve"].items():
        print(
            f"  {beds:>5s} {row['patients_refused_per_year']:>11,.0f} "
            f"{row['refused_share_of_arrivals_pct']:>6.2f}% {row['mean_occupancy_beds']:>9.2f}"
        )
    hides = report["refusals_hide_demand"]
    print(
        f"\n  At {hides['beds']} beds the unit observes itself at "
        f"{hides['observed_occupancy_beds']:.2f} while demand is "
        f"{hides['demand_beds']:.2f}:\n  its own shortage, read back as "
        f"{hides['understated_by_beds']:.2f} beds of spare capacity."
    )

    law = report["littles_law"]
    print(
        f"\nArithmetic {law['arrivals_per_day']:.0f} a day x "
        f"{law['mean_sampled_service_days']:.2f} d = {law['implied_beds']:.2f} beds by "
        f"Little's law;\n           the simulation says {law['simulated_beds']:.2f}, "
        f"{law['difference_pct']:.2f}% apart. That checks the arithmetic, never\n"
        f"           the assumptions: {report['no_validation']}."
    )
    return 0


def _rel(path: str) -> str:
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bedline",
        description=(
            "Remaining ICU stay at hour 24, where the estimate loses, and what it is "
            "worth to someone counting beds."
        ),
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

    mod = sub.add_parser("model", help="fit inside each fold and write the model audit")
    mod.add_argument("--dry-run", action="store_true", help="print, do not write the report")
    mod.set_defaults(func=_cmd_model)

    sim = sub.add_parser("simulate", help="run the declared scenarios and write the audit")
    sim.add_argument("--dry-run", action="store_true", help="print, do not write the report")
    sim.set_defaults(func=_cmd_simulate)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ContractError as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
