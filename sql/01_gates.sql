-- The six eligibility gates, in SQL. Plan 01, decisions D4 and D8.
--
-- src/bedline/gates.py states the same six rules in Python. The two must
-- agree gate by gate; tests/test_gates.py asserts it. If they ever disagree,
-- the contract has a hole -- most likely around a boundary value such as a
-- stay that ends at exactly minute 1440.
--
-- audit.py sets the two paths as DuckDB variables before running this file,
-- so it is also runnable as-is in the DuckDB CLI after two lines:
--   SET VARIABLE patient = 'data/snapshot/eicu-crd-demo-2.0/patient.csv.gz';
--   SET VARIABLE lab     = 'data/snapshot/eicu-crd-demo-2.0/lab.csv.gz';

-- Stays holding at least one lab result inside the closed window [0, 1440].
-- Negative offsets are measurements taken before the patient entered the
-- unit; D6 excludes them, so they do not satisfy G6.
CREATE OR REPLACE TEMP VIEW in_window_labs AS
SELECT DISTINCT CAST(patientunitstayid AS VARCHAR) AS stay_id
FROM read_csv(getvariable('lab'), header = true, all_varchar = true)
WHERE TRY_CAST(labresultoffset AS BIGINT) BETWEEN 0 AND 1440;

CREATE OR REPLACE TEMP VIEW stays AS
SELECT
    CAST(patientunitstayid AS VARCHAR)              AS stay_id,
    CAST(uniquepid AS VARCHAR)                      AS split_key,
    CAST(patienthealthsystemstayid AS VARCHAR)      AS hospital_stay_id,
    CAST(hospitalid AS VARCHAR)                     AS hospital_id,
    TRY_CAST(unitdischargeoffset AS BIGINT)         AS discharge_offset,
    TRIM(COALESCE(unitdischargestatus, ''))         AS unit_exit,
    TRIM(COALESCE(hospitaldischargestatus, ''))     AS hospital_exit,
    TRIM(COALESCE(age, ''))                         AS age_raw,
    TRIM(COALESCE(unitstaytype, ''))                AS stay_type,
    TRIM(COALESCE(unittype, ''))                    AS unit_type
FROM read_csv(getvariable('patient'), header = true, all_varchar = true);

-- Each gate as a boolean per stay, so the ladder can be computed both in
-- order and one gate at a time from the same definitions.
CREATE OR REPLACE TEMP VIEW gated AS
SELECT
    s.*,
    TRUE                                              AS g1,
    (s.discharge_offset IS NOT NULL
        AND s.discharge_offset > 0)                   AS g2,
    (s.discharge_offset IS NOT NULL
        AND s.discharge_offset > 1440)                AS g3,
    (s.unit_exit <> '')                               AS g4,
    (s.age_raw <> '')                                 AS g5,
    (l.stay_id IS NOT NULL)                           AS g6
FROM stays s
LEFT JOIN in_window_labs l ON l.stay_id = s.stay_id;

-- How many stays each gate would remove applied ALONE to all of them.
CREATE OR REPLACE TEMP VIEW gate_fails_alone AS
SELECT
    COUNT(*) FILTER (WHERE NOT g1) AS g1,
    COUNT(*) FILTER (WHERE NOT g2) AS g2,
    COUNT(*) FILTER (WHERE NOT g3) AS g3,
    COUNT(*) FILTER (WHERE NOT g4) AS g4,
    COUNT(*) FILTER (WHERE NOT g5) AS g5,
    COUNT(*) FILTER (WHERE NOT g6) AS g6,
    COUNT(*)                       AS total
FROM gated;

-- How many survive each prefix of the ladder, applied IN ORDER.
CREATE OR REPLACE TEMP VIEW gate_remaining AS
SELECT
    COUNT(*) FILTER (WHERE g1)                                     AS after_g1,
    COUNT(*) FILTER (WHERE g1 AND g2)                              AS after_g2,
    COUNT(*) FILTER (WHERE g1 AND g2 AND g3)                       AS after_g3,
    COUNT(*) FILTER (WHERE g1 AND g2 AND g3 AND g4)                AS after_g4,
    COUNT(*) FILTER (WHERE g1 AND g2 AND g3 AND g4 AND g5)         AS after_g5,
    COUNT(*) FILTER (WHERE g1 AND g2 AND g3 AND g4 AND g5 AND g6)  AS after_g6,
    COUNT(*)                                                       AS total
FROM gated;
