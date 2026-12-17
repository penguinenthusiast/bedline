# Why this snapshot

Bedline runs on the **eICU Collaborative Research Database Demo v2.0**, an
open-access release from PhysioNet. This page records how that was decided,
what the alternatives would have cost, and what credentialing would unlock.

## The decision, in one paragraph

The roadmap's first open question for this project was whether credentialed
MIMIC-IV access was available. It is not, yet — PhysioNet credentialing takes a
training course and a data use agreement, days to weeks, and it is the user's to
complete, not the project's to wait on. Both candidate **demo** subsets are open
access with published SHA-256 sums, so either keeps the portfolio's habit of
building on a frozen real public snapshot rather than synthetic data. Both were
downloaded and measured before choosing. The eICU demo won on one count that
mattered more than any other: it holds enough patients past hour 24 to evaluate
a model with patients, not stays, as the unit of separation.

## What was measured

Both demos were fetched and verified against PhysioNet's own `SHA256SUMS.txt`
before a single figure was computed.

| | eICU-CRD demo 2.0 | MIMIC-IV demo 2.2 |
| --- | ---: | ---: |
| Stays in the source table | 2,520 | 140 |
| Patients | 1,841 | 100 |
| Hospitals | 186 | 1 |
| **Still in the unit at hour 24** | **1,626 stays, 1,332 patients** | **117 stays, 88 patients** |
| Measurements per stay in the first day (median) | 39 lab results | 1,227 charted values |
| Distinct measurement types (median) | 30 lab names | 238 item ids |
| Access | Open, ODbL 1.0 | Open, ODbL 1.0 |

The MIMIC-IV demo is far richer per patient, and it shares a schema with the
full MIMIC-IV 3.1, so SQL written against it would transfer unchanged. But
88 patients cannot carry a patient-separated evaluation. A held-out fold would
hold roughly 26 people, and no difference in error measured on 26 people is
worth reporting. Bedline would have stalled at M1 until credentialing came
through.

The eICU demo's 1,332 hour-24 patients across 186 hospitals support the
splits, the per-hospital variation and the arrival-pattern work that M2 to M4
need. Its first-day density is thin by comparison — a median of 39 lab results
— which is a real limit on how much a model can learn, and one the case study
will state rather than hide.

## What credentialing unlocks

Credentialing is worth starting regardless, and it was recommended on day one
of this project. One PhysioNet credentialing application covers both:

- **eICU-CRD v2.0 full** — 200,859 unit stays, 139,367 patients, 208 hospitals,
  335 units, 2014–2015. Same schema as the demo, so every query, gate and test
  written in M1 transfers without edit. Requires credentialed user status and a
  per-project data use agreement.
- **MIMIC-IV v3.1** — requires credentialed status, the CITI training course
  and a data use agreement.

Because the demo and the full eICU release share a schema, M1's SQL is written
against column names that exist in both. Moving up is a change of file path and
a re-run, not a rewrite.

## What the demo is, precisely

PhysioNet describes the eICU demo as a subset covering patients from a number
of the larger hospitals. Measured, it holds **186 distinct `hospitalid`
values** — the largest contributes 40 unit stays, none reaches 50, and the
twenty largest together hold about 17.5% of the stays. It is better described
as a broad, shallow sample than as a handful of large sites, and any figure
quoted per hospital should be read with that in mind.

## Licence and redistribution

Open Data Commons Open Database License (ODbL) v1.0. This repository holds
**code and derived counts only** and redistributes no rows:
`data/snapshot/` is git-ignored, and `uv run bedline snapshot` rebuilds it from
PhysioNet, aborting if any file differs from the committed manifest. Derived
figures published here are attributed below, as ODbL requires.

## Citation

> Johnson, A., Pollard, T., Badawi, O., & Raffa, J. (2019). eICU Collaborative
> Research Database Demo (version 2.0). PhysioNet. RRID:SCR_007345.
> <https://doi.org/10.13026/gxmm-es70>

And the journal article the database is described in:

> Pollard, T. J., Johnson, A. E. W., Raffa, J. D., Celi, L. A., Mark, R. G., &
> Badawi, O. (2018). The eICU Collaborative Research Database, a freely
> available multi-center database for critical care research. Scientific Data.

PhysioNet itself:

> Goldberger, A., Amaral, L., Glass, L., Hausdorff, J., Ivanov, P. C., Mark,
> R., Mietus, J. E., Moody, G. B., Peng, C. K., & Stanley, H. E. (2000).
> PhysioBank, PhysioToolkit, and PhysioNet. Circulation, 101(23), e215–e220.
