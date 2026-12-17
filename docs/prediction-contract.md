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
| 2026-12-16 | Model fixed, M3 | Plan 03 approved. Seven variants declared in `contract.VARIANTS`, the headline fixed as `gradient_boosting_log` before any was scored, and `assert_headline_variant` refusing any other as the headline. The list is additive: a variant tried later joins the published table, it does not replace it. |
| 2026-12-16 | Conformal calibration fixed: 30% of the training fold's patients, seed 11 + fold | Drawn by patient so a patient with two stays lands wholly on one side, and never from the test fold. `conformal.assert_honest` refuses both mistakes, and `tests/test_conformal.py` first shows that the dishonest version lands nearer its promise in all five folds — otherwise the refusal would be guarding nothing. |
| 2026-12-16 | Interval levels fixed at 80% and 90%, published with width and tail coverage | A calibrated interval too wide to act on is a result, not a failure to hide. Conformal delivers 80.6% and 90.0%, at median widths of 4.57 and 6.18 days against a median remaining stay of 1.19. Quantile regression promised 80% and delivered 56.2%; it stays in the table because that measurement is what settled D4. |
| 2026-12-16 | Slice cuts use `baseline.percentile`, the nearest-rank convention declared above | The first version used numpy's default, which interpolates between neighbours and put the quartiles a fraction of a day away from the ones `reports/cohort-audit.json` publishes. Three stays sat in the wrong slice. Asserted by `tests/test_evaluate.py`. |
| 2026-12-16 | `REGR_SLOPE` returning a float NaN is written NULL | Found in M3, not M2. A signal whose readings all carry one offset gives a degenerate regression, and DuckDB returns NaN rather than NULL — a blank that passes `IS NULL` and reads as a number downstream. Five stays were affected and M2's blank count moved from 778 complete rows to 777. |
| 2026-12-16 | Simulation fixed, M4 | Plan 04 approved. One arrival into the simulation is a patient crossing minute 1,440, not a unit admission (D1), so the service time is exactly the label M1 defined and the boundary never re-enters through the simulation. |
| 2026-12-16 | Service-time sources declared, and one refused by name | Four are named in `contract.SERVICE_TIME_SOURCES`; three may be run. `model_point` — M3's estimate with no spread — is refused by `assert_service_times_carry_spread`, because it models a unit at 13.81 beds where the cohort's own stays fill 19.88. The audit publishes that figure, so the refusal can be seen working. |
| 2026-12-16 | A scenario states every assumption or does not exist | Arrival rate, bed count, case mix, service-time source, seed and run count have no defaults in `scenario.Scenario`, and every occupancy figure carries its scenario inside it rather than beside it. A figure written without one is refused. |
| 2026-12-16 | Settling time declared at 35 days, above its measured range | Averaged over 1,200 runs an empty unit stays within 2% of its settled level from somewhere between day 25 and day 34, depending on the seed block. The constant sits above the range on purpose, and `tests/test_occupancy.py` fails if the audit's measurement rises past it. |
| 2026-12-16 | Minimum run count declared at 55, above its measured range | One run's mean occupancy has a standard deviation of 0.71 beds, so 48 to 52 runs put the standard error under a tenth of a bed. Measured over 400 runs instead, the same figure wanders between 44 and 59 — a constant deciding admissibility may not itself be a draw, so the audit spends 2,000 runs on it. |
| 2026-12-16 | The sampler's bias is published, not corrected | Drawing an estimate and an independent measured error puts the mean 2.6% high and the median 20.2% high. Centring the residual pool on its median makes the median 33.7% high and the occupancy answer nearly five times worse; mean-centring buys 0.7 points. Centring is a quantity computed from the cohort, which is a fitted step, in the milestone that fits nothing. |
| 2026-12-16 | A full unit refuses and counts; it never queues | An ICU at capacity diverts rather than holding a waiting room. The consequence is published: at 22 beds the unit observes itself averaging 18.03 beds while turning away 329 patients a year, so its own shortage reads back as spare capacity. |
| 2026-12-16 | No simulated figure is ever validated against a real occupancy series | The demo records a discharge year and a time of day but never a date, so no admission timeline can be rebuilt. Little's law checks the arithmetic; nothing available checks the premises. `assert_not_a_forecast` refuses a report that describes itself otherwise. |
