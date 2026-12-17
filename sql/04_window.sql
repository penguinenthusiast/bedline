-- The window cut. Plan 02, decision D2 and boundary rung 1.
--
-- This file exists so that the time limit is written once. Every aggregate in
-- 05_labs.sql and 06_vitals.sql reads from a view defined here, and none of
-- them has the chance to forget the restriction, because none of them touches
-- the raw table. Filtering after aggregating is the single most common way a
-- table like this acquires the future, and it is invisible afterwards: the
-- number looks entirely reasonable.
--
-- Runs after 02_cohort.sql, which defines `cohort`.
--
-- audit.py and features.py set the paths as DuckDB variables, so this file is
-- also runnable as-is in the DuckDB CLI after:
--   SET VARIABLE patient = 'data/snapshot/eicu-crd-demo-2.0/patient.csv.gz';
--   SET VARIABLE lab     = 'data/snapshot/eicu-crd-demo-2.0/lab.csv.gz';
--   SET VARIABLE vitals  = 'data/snapshot/eicu-crd-demo-2.0/vitalPeriodic.csv.gz';

-- These two are TABLES, not views. A view would re-read and re-decompress the
-- gzipped CSVs on every query that touches it, and more importantly it would let
-- the filter be re-derived each time; materialising the cut once means there is
-- exactly one set of rows the features can be built from, and the boundary
-- assertions in features.py are asking about those rows rather than about a
-- definition that might be evaluated differently somewhere else.

-- Laboratory results inside the closed interval [0, 1440], for cohort stays only.
-- The two restrictions -- the window and the cohort -- are both here, so a query
-- reading this view cannot accidentally include an ineligible stay either.
CREATE OR REPLACE TEMP TABLE lab_window AS
SELECT
    c.stay_id,
    TRIM(l.labname)                             AS labname,
    TRY_CAST(l.labresultoffset AS BIGINT)       AS offset_minutes,
    TRY_CAST(l.labresult AS DOUBLE)             AS value
FROM read_csv(getvariable('lab'), header = true, all_varchar = true) l
JOIN cohort c ON c.stay_id = CAST(l.patientunitstayid AS VARCHAR)
WHERE TRY_CAST(l.labresultoffset AS BIGINT) BETWEEN 0 AND 1440;

-- The monitor feed, one row per observation, unpivoted to (signal, value) so
-- that one set of aggregates serves every signal instead of eighteen copies.
-- A blank string is not zero: TRY_CAST leaves it NULL and the aggregates skip it.
CREATE OR REPLACE TEMP TABLE vital_window AS
SELECT stay_id, offset_minutes, signal, value
FROM (
    SELECT
        c.stay_id,
        TRY_CAST(v.observationoffset AS BIGINT) AS offset_minutes,
        TRY_CAST(NULLIF(TRIM(v.heartrate), '')         AS DOUBLE) AS heartrate,
        TRY_CAST(NULLIF(TRIM(v.sao2), '')              AS DOUBLE) AS sao2,
        TRY_CAST(NULLIF(TRIM(v.respiration), '')       AS DOUBLE) AS respiration,
        TRY_CAST(NULLIF(TRIM(v.systemicsystolic), '')  AS DOUBLE) AS systemicsystolic,
        TRY_CAST(NULLIF(TRIM(v.cvp), '')               AS DOUBLE) AS cvp,
        TRY_CAST(NULLIF(TRIM(v.pasystolic), '')        AS DOUBLE) AS pasystolic,
        TRY_CAST(NULLIF(TRIM(v.icp), '')               AS DOUBLE) AS icp,
        TRY_CAST(NULLIF(TRIM(v.st1), '')               AS DOUBLE) AS st1,
        TRY_CAST(NULLIF(TRIM(v.st2), '')               AS DOUBLE) AS st2,
        TRY_CAST(NULLIF(TRIM(v.st3), '')               AS DOUBLE) AS st3
    FROM read_csv(getvariable('vitals'), header = true, all_varchar = true) v
    JOIN cohort c ON c.stay_id = CAST(v.patientunitstayid AS VARCHAR)
    WHERE TRY_CAST(v.observationoffset AS BIGINT) BETWEEN 0 AND 1440
)
UNPIVOT (value FOR signal IN (
    heartrate, sao2, respiration, systemicsystolic, cvp, pasystolic, icp, st1, st2, st3
));

-- Every stay's own window, for the boundary tests to assert against. If a
-- measurement reached a feature from outside [0, 1440], this is the view that
-- proves it, because it is the only definition of "inside" the project has.
CREATE OR REPLACE TEMP VIEW window_bounds AS
SELECT
    0    AS window_start_minute,
    1440 AS window_end_minute,
    MIN(offset_minutes) AS earliest_lab_used,
    MAX(offset_minutes) AS latest_lab_used
FROM lab_window;
