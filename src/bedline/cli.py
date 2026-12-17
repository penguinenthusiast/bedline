"""Two commands: fetch the snapshot, and rebuild the audit."""

from __future__ import annotations

import argparse
import sys

from bedline import audit, snapshot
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bedline", description="Remaining ICU stay at hour 24 — milestone 1 fits nothing."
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

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ContractError as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
