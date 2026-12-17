# Bedline

**Remaining ICU stay at hour 24, and an explicitly simulated bed-demand
planner.** It freezes a public critical-care snapshot, writes down what a model
may know at the prediction moment, counts how many stays each eligibility rule
removes — and then publishes where the resulting model loses, which is most of
the ward.

Status: **M3 built.** The cohort is frozen, the feature table is built, the
folds are drawn, and the model is fitted inside them. It beats the baseline by
two hours and is worse than it for most patients — see below, which is the
order those two facts belong in. See
[Plan 01](docs/plans/plan-01-hour-24-boundary-audit.html) for the cohort,
[Plan 02](docs/plans/plan-02-feature-table.html) for the table and
[Plan 03](docs/plans/plan-03-evaluate-stay-estimates.html) for the model.

---

## The question

Standing at a patient's bedside exactly 24 hours after they reached intensive
care, with their chart and nothing else: **how much longer will they occupy
this bed?** Every feature this project builds has to be something that chart
already contains. Nothing from later in the stay, and nothing that only becomes
true when the patient leaves.

## What M1 established

The snapshot is the **eICU Collaborative Research Database Demo v2.0** —
open access under ODbL 1.0, fetched from PhysioNet and checked against the
SHA-256 sums the publisher releases beside the data. It holds **2,520** unit
stays across 186 hospitals.

Six eligibility gates reduce that to the analysis cohort. Each is reported
twice: how many stays it removes applied in order, and how many it would remove
applied **alone** to the whole table — because a gate standing behind an
earlier one has never actually run, and reported only in sequence it is
indistinguishable from a gate with nothing to catch.

| | Rule | Remaining | Removed in order | Fails alone |
| --- | --- | ---: | ---: | ---: |
| G1 | Row present in `patient` | 2,520 | 0 | 0 |
| G2 | `unitdischargeoffset` recorded and > 0 | 2,508 | 12 | 12 |
| G3 | Still in the unit at minute 1,440 | 1,626 | 882 | 894 |
| G4 | `unitdischargestatus` recorded | 1,626 | **0** | **2** |
| G5 | Age recorded | 1,624 | 2 | 4 |
| G6 | At least one lab result inside `[0, 1440]` | **1,595** | 29 | 173 |

G4 is the row worth looking at. In sequence it removes nothing and reads as a
clean field; alone it says two stays have no recorded exit status. Both are
short stays that G3 had already taken out. The gate works — it has simply
never been reached.

The cohort is **1,595** stays from **1,311** patients. 198 of those patients
hold more than one eligible stay, up to eight, which is why evaluation folds
are grouped by the patient and never by the stay.

**The bar every later model has to beat:** predict the cohort median,
**1.19 days**, for every patient, and the mean absolute error is
**1.92 days**. That figure is published now, before any model exists, so M3's
comparison is a prediction made in advance rather than a reaction to a
disappointing number.

## What M2 built

One row per eligible stay, **73** columns, every one of them computable from
the chart as it stood at minute 1,440. The label is not among them: it lives
in a separate file and is joined only when a score is computed.

Plan 01 had sketched this table as "first, last, minimum, maximum and slope per
measurement". That was written before anything had counted the measurements.
Counting them changed the design:

| | Measured | What the data supports |
| --- | --- | --- |
| Laboratory tests | **46,430** stay-and-test pairs inside the window, **31,661** of them — **68.2%** — holding exactly one result | one value and a flag; four of the five aggregates would have been copies and the fifth undefined |
| Bedside monitor | heart rate on 96.7% of stays, median **285** readings in the first day | six aggregates, the slope included |

So **18** laboratory tests earn a value and a `measured_` flag, three dense
monitor signals get six aggregates each, and the signals too thin to carry a
number — an arterial line at 18.4% of stays, an intracranial probe at 0.4% —
become presence flags. A flag is true only if the device reported *inside the
window*: one inserted on day three says nothing about the patient on day one.

Nothing is filled in. **777** of the 1,595 rows have no blank at all; the rest
keep theirs, because choosing a replacement value is a fitted step and fitted
steps belong inside a training fold, in M3.

The folds are drawn here and committed, not recomputed on demand — a different
shuffle would quietly change every number M3 reports. Five folds grouped by
patient, 319 stays each. A second, stricter split holds out whole hospitals,
and the ten patients seen at more than one hospital are removed from the
held-out side rather than waved away.

## What M3 found

Gradient boosting on the log of the label, fitted inside each training fold,
reaches **1.84 days** of mean absolute error against the median baseline's
**1.92**. That is a gain of **1.98 hours**, or **4.3%**, and it is real: the
model wins in all five folds and a paired bootstrap puts the improvement
between 0.03 and 0.13 days with 95% confidence.

It is also, read alone, misleading. Per stay the contest is close to a coin
toss — the model is nearer the truth on **53.5%** of them — and split by how
long the stay actually ran, it loses on the three slices holding three quarters
of the patients:

| Slice | Stays | Baseline | Model | |
| --- | ---: | ---: | ---: | --- |
| Shortest quarter | 399 | 0.96 | 1.15 | model worse |
| Second quarter | 399 | 0.32 | 0.75 | model worse |
| Third quarter | 399 | 0.70 | 0.77 | model worse |
| p75 to p90 | 239 | 2.72 | 1.97 | model better |
| Longest tenth | 159 | 10.25 | 8.84 | model better |

Cut where a capacity planner would cut it — a stay running more than a further
week — the picture is starker. On those **113** stays the baseline is wrong by
**12.33** days and the model by **10.88**. On the other **1,482** the baseline
is wrong by 1.13 days and the model by 1.15. **The model is slightly worse for
93% of patients and buys the entire headline from the other 7%.** That
sentence, not the first one, is the finding.

Two results sit beside it. Fitted without ever seeing 36 of the 186 hospitals,
the gain survives on those unseen sites, so the model has not quietly learned
which hospital discharges quickly. And asked the ranking question instead —
*will this stay run more than a further week?* — the same features reach an
AUC of **0.735**, and the 113 stays ranked highest hold 23.9% true long stays
against a 7.1% base rate. A usable signal, and a different shape of answer.

The estimate ships with an interval, and the interval was measured rather than
assumed. Quantile regression promises 80% coverage and delivers 56.2%. Split
conformal promises 80% and delivers 80.6% — but it keeps that promise by being
4.57 days wide, for a cohort whose median remaining stay is 1.19 days. Both
numbers are published. "Correctly calibrated" and "useful" are different
properties.

## Reproducing it

```bash
uv run bedline snapshot     # fetch the five tables, verify against PhysioNet
uv run bedline audit        # rebuild reports/cohort-audit.json
uv run bedline features     # build the table, the labels and the folds
uv run bedline model        # fit inside the folds, write the model audit
uv run python -m unittest discover -s tests
```

The data files are not committed. `uv run bedline snapshot` rebuilds them and
aborts if a single byte differs from the manifest. Tests that need rows skip
with a message naming that command; the tests that check the boundary rules
build their own rows and always run.

## Layout

| Path | What it holds |
| --- | --- |
| `src/bedline/contract.py` | The prediction-time contract, and the errors raised when it is broken |
| `src/bedline/gates.py` | The six gates in Python |
| `sql/01_gates.sql` | The same six gates in SQL — the two must agree |
| `src/bedline/audit.py` | The audit, and the cross-check between the two |
| `src/bedline/baseline.py` | The median baseline and the label's order statistics |
| `sql/04_window.sql` | The window cut — the one filter every aggregate reads from |
| `sql/05_labs.sql`, `sql/06_vitals.sql`, `sql/07_features.sql` | The feature table, in SQL |
| `src/bedline/features.py` | Builds it, refuses it if it is the wrong shape, writes it |
| `src/bedline/splits.py` | The folds, and the hospital-held-out split |
| `src/bedline/coverage.py` | The feature audit |
| `src/bedline/model.py` | The seven variants, each fitted inside one fold |
| `src/bedline/conformal.py` | The interval, and the two ways of faking its coverage |
| `src/bedline/evaluate.py` | The slice report — the headline, as D5 has it |
| `data/features/folds.csv` | Which patient landed in which fold — a result, so it is committed |
| `data/features/predictions.csv` | One row per stay: truth, baseline, prediction, interval |
| `reports/*.json` | Every figure this project quotes, one file per milestone |
| `docs/prediction-contract.md` | The contract in prose |
| `docs/data-source.md` | Why this snapshot, what the alternatives cost |

## How the figures stay honest

Every number above comes from `reports/cohort-audit.json`,
`reports/feature-audit.json` or `reports/model-audit.json`.
`tests/test_reported_figures.py` reads this README and the plans back and fails
in both directions: a published figure that does not appear in the prose, and
a number in the prose that the audit report does not hold. Adding a figure to
a sentence without adding it to the audit is itself a failure.

## What this is not

Not a forecast for any real ward, unit or day. Not a clinical decision aid: a
model that is worse than a one-line rule for 93% of patients has no business at
a bedside, and the slice table above is published precisely so that nobody has
to take the headline on trust. The occupancy model arriving in
M4 is a discrete-event simulation whose arrival and service assumptions are
chosen by hand; it answers what a set of assumptions implies, not what a
hospital will experience. Not clinical advice.

## Data

eICU Collaborative Research Database Demo (version 2.0). Johnson, A.,
Pollard, T., Badawi, O., & Raffa, J. (2019). PhysioNet.
[doi:10.13026/gxmm-es70](https://doi.org/10.13026/gxmm-es70). Licensed under
the Open Data Commons Open Database License (ODbL) v1.0 — this repository
holds code and derived counts, and redistributes no rows.
