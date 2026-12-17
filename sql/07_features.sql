-- The feature table, assembled. Plan 02, "The feature table, block by block".
--
-- One row per eligible stay, around seventy columns, every one computable from
-- the chart as it stood at minute 1,440. The label is NOT here: it lives in
-- `label_table` below and is written to a separate file, so that a careless
-- SELECT * cannot train a model on the answer. contract.assert_no_label_column
-- refuses the table if that ever stops being true.
--
-- Runs after 05_labs.sql and 06_vitals.sql.

-- Admission-time facts. Every column here is settled before the patient reaches
-- the unit, so none of them can reach past the prediction time. The one to
-- watch is hospital_admit_offset: it is NEGATIVE, counting backwards from unit
-- admission, so a sign error turns a long pre-ICU hospital stay into a short one.
CREATE OR REPLACE TEMP VIEW admission_features AS
SELECT
    s.stay_id,
    CASE WHEN s.age_raw = '> 89' THEN 90 ELSE TRY_CAST(s.age_raw AS INTEGER) END AS age_years,
    (s.age_raw = '> 89')                                        AS age_is_capped,
    NULLIF(TRIM(COALESCE(p.gender, '')), '')                    AS gender,
    NULLIF(s.unit_type, '')                                     AS unittype,
    NULLIF(s.stay_type, '')                                     AS unitstaytype,
    NULLIF(TRIM(COALESCE(p.unitadmitsource, '')), '')           AS unitadmitsource,
    TRY_CAST(NULLIF(TRIM(COALESCE(p.admissionweight, '')), '') AS DOUBLE)  AS admissionweight,
    TRY_CAST(NULLIF(TRIM(COALESCE(p.admissionheight, '')), '') AS DOUBLE)  AS admissionheight,
    TRY_CAST(NULLIF(TRIM(COALESCE(p.unitvisitnumber, '')), '') AS INTEGER) AS unitvisitnumber,
    TRY_CAST(NULLIF(TRIM(COALESCE(p.hospitaladmitoffset, '')), '') AS BIGINT) AS hospital_admit_offset
FROM cohort s
JOIN read_csv(getvariable('patient'), header = true, all_varchar = true) p
     ON CAST(p.patientunitstayid AS VARCHAR) = s.stay_id;

-- How much measuring happened inside the window. Within this cohort a count
-- cannot encode a shortened window, because gate G3 guarantees every stay has a
-- complete 24 hours -- Plan 01 flagged that risk for the wider table and the
-- eligibility rule removes it here.
CREATE OR REPLACE TEMP VIEW intensity_features AS
SELECT
    c.stay_id,
    COALESCE(l.results, 0)          AS lab_results_in_window,
    COALESCE(l.distinct_labs, 0)    AS distinct_labs_in_window,
    COALESCE(v.readings, 0)         AS vital_readings_in_window
FROM cohort c
LEFT JOIN (
    SELECT stay_id, COUNT(*) AS results, COUNT(DISTINCT labname) AS distinct_labs
    FROM lab_window GROUP BY stay_id
) l ON l.stay_id = c.stay_id
LEFT JOIN (
    SELECT stay_id, COUNT(*) AS readings FROM vital_window GROUP BY stay_id
) v ON v.stay_id = c.stay_id;

CREATE OR REPLACE TEMP VIEW feature_table AS
SELECT
    c.stay_id AS patientunitstayid,
    a.* EXCLUDE (stay_id),
    lf.* EXCLUDE (stay_id),
    vf.* EXCLUDE (stay_id),
    df.* EXCLUDE (stay_id),
    i.* EXCLUDE (stay_id)
FROM cohort c
JOIN admission_features a  ON a.stay_id  = c.stay_id
JOIN lab_features       lf ON lf.stay_id = c.stay_id
JOIN vital_features     vf ON vf.stay_id = c.stay_id
JOIN device_features    df ON df.stay_id = c.stay_id
JOIN intensity_features i  ON i.stay_id  = c.stay_id
ORDER BY CAST(c.stay_id AS BIGINT);

-- The answer, kept apart. Joined to the features only when a score is computed.
CREATE OR REPLACE TEMP VIEW label_table AS
SELECT
    stay_id AS patientunitstayid,
    remaining_stay_days,
    unit_exit,
    hospital_exit
FROM cohort
ORDER BY CAST(stay_id AS BIGINT);

-- D6, the bounded sensitivity. Plan 01 excluded every measurement taken before
-- unit admission and recorded the exclusion as a question for M2. The unbounded
-- version is indefensible: a third of those rows predate the patient's current
-- hospital admission by up to 47 days, which is a previous hospital stay.
-- Bounded at hospitaladmitoffset the question becomes a reasonable one -- what a
-- clinician could have seen since this patient reached this hospital -- and this
-- view measures what admitting them would change. It feeds the report only; no
-- feature reads it.
CREATE OR REPLACE TEMP VIEW pre_admission_sensitivity AS
SELECT
    COUNT(*)                                                       AS rows_before_unit_admission,
    COUNT(*) FILTER (WHERE offset_minutes >= hospital_admit_offset) AS rows_within_this_hospital_stay,
    COUNT(DISTINCT stay_id) FILTER (
        WHERE offset_minutes >= hospital_admit_offset)             AS stays_affected,
    MIN(offset_minutes)                                            AS earliest_offset
FROM (
    SELECT
        c.stay_id,
        TRY_CAST(l.labresultoffset AS BIGINT) AS offset_minutes,
        a.hospital_admit_offset
    FROM read_csv(getvariable('lab'), header = true, all_varchar = true) l
    JOIN cohort c ON c.stay_id = CAST(l.patientunitstayid AS VARCHAR)
    JOIN admission_features a ON a.stay_id = c.stay_id
    WHERE TRY_CAST(l.labresultoffset AS BIGINT) < 0
      AND a.hospital_admit_offset IS NOT NULL
);
