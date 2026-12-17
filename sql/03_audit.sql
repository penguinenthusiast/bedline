-- The cohort audit. Plan 01, milestone 1. Fits nothing: every figure here is
-- a count, a share or an order statistic. Runs after 02_cohort.sql.
--
-- Window functions appear here deliberately: the measurement-rate view is the
-- first use of the temporal SQL the project is partly about, and it is the
-- finding that makes a plain "number of measurements" feature suspect -- the
-- rate falls through the first day, so the count partly encodes how recently
-- the patient was admitted rather than how sick they are.

-- Shape of the cohort.
CREATE OR REPLACE TEMP VIEW cohort_shape AS
SELECT
    COUNT(*)                          AS stays,
    COUNT(DISTINCT split_key)         AS patients,
    COUNT(DISTINCT hospital_stay_id)  AS hospital_stays,
    COUNT(DISTINCT hospital_id)       AS hospitals,
    COUNT(*) FILTER (WHERE age_is_capped)              AS age_capped,
    COUNT(*) FILTER (WHERE unit_exit = 'Alive')        AS exit_alive,
    COUNT(*) FILTER (WHERE unit_exit = 'Expired')      AS exit_died,
    COUNT(*) FILTER (WHERE hospital_exit = 'Expired')  AS hospital_deaths
FROM cohort;

-- D7: how much repeat structure a stay-level split would leak.
CREATE OR REPLACE TEMP VIEW repeat_structure AS
SELECT
    COUNT(*) FILTER (WHERE stays > 1) AS patients_with_repeats,
    MAX(stays)                        AS max_stays_one_patient
FROM patient_stay_counts;

-- The label, as order statistics. Nothing is fitted.
CREATE OR REPLACE TEMP VIEW label_shape AS
SELECT
    MIN(remaining_stay_days)                                  AS min_days,
    MAX(remaining_stay_days)                                  AS max_days,
    AVG(remaining_stay_days)                                  AS mean_days,
    COUNT(*) FILTER (WHERE remaining_stay_days > 7)           AS over_a_further_week
FROM cohort;

CREATE OR REPLACE TEMP VIEW exit_breakdown AS
SELECT unit_exit, COUNT(*) AS stays
FROM cohort GROUP BY unit_exit ORDER BY stays DESC;

CREATE OR REPLACE TEMP VIEW stay_type_breakdown AS
SELECT stay_type, COUNT(*) AS stays
FROM cohort GROUP BY stay_type ORDER BY stays DESC;

-- Measurement frequency across the first day, for the cohort only.
-- The window function carries the running share, which is what makes the
-- front-loading visible rather than merely present.
-- `//` is integer division. DuckDB's `/` returns a DOUBLE, and casting that to
-- INTEGER rounds to nearest, which would make each bucket straddle two hours:
-- minute 1,410 would land in hour 24 rather than hour 23.
-- Minute 1,440 is the closed end of the window and would otherwise sit alone
-- in a 25th bucket one minute wide, reading as the quietest hour of the day.
-- It joins hour 23 instead.
CREATE OR REPLACE TEMP VIEW lab_hours AS
SELECT
    LEAST(TRY_CAST(l.labresultoffset AS BIGINT) // 60, 23) AS hour,
    COUNT(*)                                                    AS results
FROM read_csv(getvariable('lab'), header = true, all_varchar = true) l
JOIN cohort c ON c.stay_id = CAST(l.patientunitstayid AS VARCHAR)
WHERE TRY_CAST(l.labresultoffset AS BIGINT) BETWEEN 0 AND 1440
GROUP BY hour;

CREATE OR REPLACE TEMP VIEW lab_hours_cumulative AS
SELECT
    hour,
    results,
    SUM(results) OVER (ORDER BY hour ROWS UNBOUNDED PRECEDING) AS running_results,
    SUM(results) OVER ()                                       AS all_results
FROM lab_hours
ORDER BY hour;

-- Where the lab table sits relative to each stay's own window. These three
-- counts are the measured case for rungs 1, 2 and 4 of the boundary ladder.
CREATE OR REPLACE TEMP VIEW lab_placement AS
SELECT
    COUNT(*)                                                       AS rows_total,
    COUNT(*) FILTER (WHERE offset_minutes < 0)                     AS before_admission,
    COUNT(*) FILTER (WHERE offset_minutes BETWEEN 0 AND 1440)       AS in_window,
    COUNT(*) FILTER (WHERE discharge_offset IS NOT NULL
                       AND offset_minutes > discharge_offset)      AS after_unit_discharge
FROM (
    SELECT
        TRY_CAST(l.labresultoffset AS BIGINT) AS offset_minutes,
        s.discharge_offset
    FROM read_csv(getvariable('lab'), header = true, all_varchar = true) l
    LEFT JOIN stays s ON s.stay_id = CAST(l.patientunitstayid AS VARCHAR)
);

-- Per-stay first-day density, for the cohort.
-- What the closed end of the window is worth, in rows. "The first day" is
-- ambiguous at exactly minute 1,440; this is how many lab results the
-- ambiguity covers, and the reason the contract states the interval rather
-- than leaving it to be read.
CREATE OR REPLACE TEMP VIEW window_edge AS
SELECT
    TRY_CAST(labresultoffset AS BIGINT) AS minute,
    COUNT(*)                            AS results
FROM read_csv(getvariable('lab'), header = true, all_varchar = true)
WHERE TRY_CAST(labresultoffset AS BIGINT) BETWEEN 1439 AND 1441
GROUP BY minute
ORDER BY minute;

CREATE OR REPLACE TEMP VIEW cohort_lab_density AS
SELECT
    c.stay_id,
    COUNT(*)                     AS results,
    COUNT(DISTINCT l.labname)    AS distinct_names
FROM cohort c
JOIN read_csv(getvariable('lab'), header = true, all_varchar = true) l
     ON c.stay_id = CAST(l.patientunitstayid AS VARCHAR)
WHERE TRY_CAST(l.labresultoffset AS BIGINT) BETWEEN 0 AND 1440
GROUP BY c.stay_id;
