# Bedline

**Remaining ICU stay at hour 24, and an explicitly simulated bed-demand
planner.** Milestone 1 fits nothing: it freezes a public critical-care
snapshot, writes down what a model may know at the prediction moment, and
counts how many stays each eligibility rule removes.

Status: **M2 built.** The cohort is frozen, the feature table is built, and
the evaluation folds are drawn. Nothing is fitted yet. See
[Plan 01](docs/plans/plan-01-hour-24-boundary-audit.html) for the cohort and
[Plan 02](docs/plans/plan-02-feature-table.html) for the table.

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

Nothing is filled in. **778** of the 1,595 rows have no blank at all; the rest
keep theirs, because choosing a replacement value is a fitted step and fitted
steps belong inside a training fold, in M3.

The folds are drawn here and committed, not recomputed on demand — a different
shuffle would quietly change every number M3 reports. Five folds grouped by
patient, 319 stays each. A second, stricter split holds out whole hospitals,
and the ten patients seen at more than one hospital are removed from the
held-out side rather than waved away.

## Reproducing it

```bash
uv run bedline snapshot     # fetch the five tables, verify against PhysioNet
uv run bedline audit        # rebuild reports/cohort-audit.json
uv run bedline features     # build the table, the labels and the folds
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
| `data/features/folds.csv` | Which patient landed in which fold — a result, so it is committed |
| `reports/cohort-audit.json`, `reports/feature-audit.json` | Every figure this project quotes |
| `docs/prediction-contract.md` | The contract in prose |
| `docs/data-source.md` | Why this snapshot, what the alternatives cost |

## How the figures stay honest

Every number above comes from `reports/cohort-audit.json` or
`reports/feature-audit.json`.
`tests/test_reported_figures.py` reads this README and the plans back and fails
in both directions: a published figure that does not appear in the prose, and
a number in the prose that the audit report does not hold. Adding a figure to
a sentence without adding it to the audit is itself a failure.

## What this is not

Not a forecast for any real ward, unit or day. The occupancy model arriving in
M4 is a discrete-event simulation whose arrival and service assumptions are
chosen by hand; it answers what a set of assumptions implies, not what a
hospital will experience. Not clinical advice.

## Data

eICU Collaborative Research Database Demo (version 2.0). Johnson, A.,
Pollard, T., Badawi, O., & Raffa, J. (2019). PhysioNet.
[doi:10.13026/gxmm-es70](https://doi.org/10.13026/gxmm-es70). Licensed under
the Open Data Commons Open Database License (ODbL) v1.0 — this repository
holds code and derived counts, and redistributes no rows.
