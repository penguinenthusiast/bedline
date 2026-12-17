-- The analysis cohort and its label. Plan 01, decisions D4, D5 and D7.
-- Runs after 01_gates.sql, which defines `gated`.
--
-- The label is remaining ICU stay in days measured from the prediction time:
--     (unitdischargeoffset - 1440) / 1440
-- It is defined only for stays that pass G3, which is why the gate is a
-- strict inequality: a stay ending at exactly minute 1440 has no remainder
-- to predict, and would enter the label as a hard zero.
CREATE OR REPLACE TEMP VIEW cohort AS
SELECT
    stay_id,
    split_key,
    hospital_stay_id,
    hospital_id,
    discharge_offset,
    (discharge_offset - 1440) / 1440.0 AS remaining_stay_days,
    unit_exit,
    hospital_exit,
    age_raw,
    (age_raw = '> 89')                 AS age_is_capped,
    stay_type,
    unit_type
FROM gated
WHERE g1 AND g2 AND g3 AND g4 AND g5 AND g6;

-- D7: folds are grouped by the patient, never the stay. This view exists so
-- the repeat-stay structure is visible in SQL rather than asserted in prose.
CREATE OR REPLACE TEMP VIEW patient_stay_counts AS
SELECT split_key, COUNT(*) AS stays
FROM cohort
GROUP BY split_key;
