# The prediction-time contract

One rule, written down before anything is fitted: **a feature may only use
information that existed at minute 1,440 of the ICU stay.** Everything below
follows from it.

The machine-readable copy of this contract is
`PredictionContract` in [`src/bedline/contract.py`](../src/bedline/contract.py),
and it is written into every audit report under `"contract"`. If the two ever
disagree, the code is right and this page is stale.

## In plain terms

Imagine standing at a patient's bedside exactly 24 hours after they arrived in
intensive care, with their chart in front of you and nothing else. You may read
anything already written in it. You may not know how long they will stay, how
they will leave, or anything a nurse will write tomorrow. That is the position
every number in this project is computed from. Breaking the rule is easy and
usually invisible: the model gets better, nobody can say why, and the
improvement vanishes the first time it meets a patient whose future has not
happened yet.

## The terms

| Term | Value | Why |
| --- | --- | --- |
| Snapshot | `eicu-crd-demo-2.0` | Open access, ODbL 1.0, checksummed against the publisher. See [data-source.md](data-source.md). |
| Time zero | Unit admission, offset `0` | eICU stores every event as minutes from unit admission, so the boundary is one integer comparison rather than date arithmetic. |
| Prediction time | Minute **1,440** | The end of hour 24. |
| Feature window | The **closed** interval `[0, 1440]` | Closed at both ends, and stated, because "the first day" is ambiguous at both. |
| Label | `(unitdischargeoffset - 1440) / 1440` days | Remaining ICU stay measured from the prediction time, not total length of stay. |
| Eligibility | `unitdischargeoffset > 1440`, strictly | A stay ending at exactly minute 1,440 has no remainder to predict and would enter the label as a hard zero. |
| Row key | `patientunitstayid` | One row of analysis per unit stay. Uniqueness is asserted, not assumed. |
| Split key | `uniquepid` | Folds are grouped by the **patient**. Some patients hold several eligible stays. |
| Exit modes | `Alive`, `Expired` | Both end bed occupancy, so both stay in the label; the mode is carried beside every result rather than folded into it. |
| Headline metric | `mean_absolute_error_days` | Fixed before any model exists, so M3 cannot pick the metric that flatters it. |
| Pre-admission measurements | Excluded in M1 | A declared M2 sensitivity, not a silent choice. See D6 in Plan 01. |

## What this project may output

Patient-level retrospective estimates of remaining stay, and occupancy figures
that are **explicitly simulated**. Never a forecast for a named ward, a named
unit or a named day. The simulator is a discrete-event model whose arrival and
service assumptions are chosen by hand; it is a way of asking what a set of
assumptions implies, not a prediction of what a hospital will experience.

## Columns that cannot be features

Some fields are not late-arriving — they do not exist at all until the patient
leaves. No timestamp check can catch them, because they carry no timestamp.
They are refused by name, from
`DISCHARGE_TIME_COLUMNS` in `contract.py`, and the whole
`apachePatientResult` table is refused along with them: every column of it is
scored at unit discharge.

`assert_feature_sources(columns, table=...)` raises `BoundaryError` naming the
offending column. It is tested in
[`tests/test_boundary.py`](../tests/test_boundary.py) with a column whose name
gives nothing away — `actualiculos` reads like an admission field and is in
fact the answer.

## Capped ages

eICU records any age above 89 as the string `> 89`. `parse_age` returns
`(90, True)`: a declared floor, flagged as capped, never a silent `0`, `NaN` or
null. Any figure computed across ages is published with the capped count beside
it.

## Changing any of this

A change to a value on this page is a change to the contract, not a tweak. It
is recorded here with the date and the reason, and the audit report is rebuilt
so that every published figure moves with it.

| Date | Change | Reason |
| --- | --- | --- |
| 2026-12-16 | Contract written, M1 | Plan 01 approved. |
| 2026-12-16 | Percentiles declared as nearest-rank | Three common conventions disagreed in the second decimal of p95. Declaring one keeps the published figure reproducible. See `baseline.percentile`. |
| 2026-12-16 | Feature set named, M2 | Plan 02 approved. The 18 laboratory tests clearing 70% coverage, three dense monitor signals with six aggregates each, five device-presence flags, ten admission-time columns and three intensity counts. Named in the contract so that a change to the table is a change recorded here, not an edit to a query. |
| 2026-12-16 | "Measured" defined as at least one numeric result inside the window | A result recorded as text leaves the value blank, so the flag follows the value and the two can never disagree. Checked on every laboratory column by `features.assert_properties`. |
| 2026-12-16 | Folds fixed: five, grouped by `uniquepid`, seed 7, written to `data/features/folds.csv` | A different shuffle would change every figure M3 reports, so the assignment is a result and is committed rather than recomputed. A second hospital-held-out split is reported beside it, with patients seen at more than one hospital removed from the held-out side. |
