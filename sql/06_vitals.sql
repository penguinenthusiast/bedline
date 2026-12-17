-- Vital-sign features and device-presence flags. Plan 02, decisions D3 and D4.
--
-- This is where the window functions earn their place. Heart rate reaches 96.7%
-- of the cohort with a median of 285 readings in the first day, so a minimum, a
-- maximum and a trend all mean something here in a way they do not for a blood
-- test taken once.
--
-- Every view below reads `vital_window` from 04_window.sql, which is already
-- restricted to [0, 1440] and to cohort stays. That is deliberate: the frame of
-- a window function is bounded by the rows it is given, so a slope cannot be
-- fitted through a reading from day three unless someone reaches past this view
-- to the raw table. Boundary rung 2 in Plan 02 is a test for exactly that.
--
-- The slope is the least-squares slope of value against time, converted to
-- units per HOUR so the number is readable: regr_slope gives units per minute.

-- The last reading inside the window, per stay and signal. As with the labs, a
-- tie on the offset is broken by the larger value so the result is stable.
CREATE OR REPLACE TEMP VIEW vital_last AS
SELECT stay_id, signal, value AS last_value
FROM (
    SELECT
        stay_id,
        signal,
        value,
        ROW_NUMBER() OVER (
            PARTITION BY stay_id, signal
            ORDER BY offset_minutes DESC, value DESC
        ) AS rank_in_window
    FROM vital_window
)
WHERE rank_in_window = 1;

CREATE OR REPLACE TEMP VIEW vital_summary AS
SELECT
    w.stay_id,
    w.signal,
    COUNT(*)                                           AS reading_count,
    MIN(w.value)                                       AS min_value,
    MAX(w.value)                                       AS max_value,
    AVG(w.value)                                       AS mean_value,
    -- A slope needs two DISTINCT times. With one reading regr_slope is NULL,
    -- which is the honest answer rather than a zero that reads as "flat".
    -- With several readings that all carry the same offset the regression is
    -- 0/0 and DuckDB returns a float NaN instead -- a value that passes
    -- IS NULL and reads as a number everywhere downstream. Five stays in this
    -- cohort are in that position, and M2's blank count missed all five until
    -- M3 loaded the table into arrays and found them. Both cases say the same
    -- thing, that the slope is undefined, so both are written NULL.
    CASE
        WHEN isnan(REGR_SLOPE(w.value, w.offset_minutes)) THEN NULL
        ELSE REGR_SLOPE(w.value, w.offset_minutes) * 60
    END                                                AS slope_per_hour
FROM vital_window w
GROUP BY w.stay_id, w.signal;

-- One row per stay and signal, carrying every aggregate together, so the pivot
-- below reads from a single source and cannot misalign "last" against the rest.
CREATE OR REPLACE TEMP VIEW vital_stats AS
SELECT
    s.stay_id,
    s.signal,
    s.reading_count,
    s.min_value,
    s.max_value,
    s.mean_value,
    s.slope_per_hour,
    l.last_value
FROM vital_summary s
LEFT JOIN vital_last l ON l.stay_id = s.stay_id AND l.signal = s.signal;

CREATE OR REPLACE TEMP VIEW vital_features AS
SELECT
    c.stay_id,
    COALESCE(MAX(s.reading_count)  FILTER (WHERE s.signal = 'heartrate'), 0) AS count_heartrate,
    MAX(s.min_value)      FILTER (WHERE s.signal = 'heartrate')              AS min_heartrate,
    MAX(s.max_value)      FILTER (WHERE s.signal = 'heartrate')              AS max_heartrate,
    MAX(s.mean_value)     FILTER (WHERE s.signal = 'heartrate')              AS mean_heartrate,
    MAX(s.last_value)     FILTER (WHERE s.signal = 'heartrate')              AS last_heartrate,
    MAX(s.slope_per_hour) FILTER (WHERE s.signal = 'heartrate')              AS slope_heartrate,
    COALESCE(MAX(s.reading_count)  FILTER (WHERE s.signal = 'sao2'), 0) AS count_sao2,
    MAX(s.min_value)      FILTER (WHERE s.signal = 'sao2')              AS min_sao2,
    MAX(s.max_value)      FILTER (WHERE s.signal = 'sao2')              AS max_sao2,
    MAX(s.mean_value)     FILTER (WHERE s.signal = 'sao2')              AS mean_sao2,
    MAX(s.last_value)     FILTER (WHERE s.signal = 'sao2')              AS last_sao2,
    MAX(s.slope_per_hour) FILTER (WHERE s.signal = 'sao2')              AS slope_sao2,
    COALESCE(MAX(s.reading_count)  FILTER (WHERE s.signal = 'respiration'), 0) AS count_respiration,
    MAX(s.min_value)      FILTER (WHERE s.signal = 'respiration')              AS min_respiration,
    MAX(s.max_value)      FILTER (WHERE s.signal = 'respiration')              AS max_respiration,
    MAX(s.mean_value)     FILTER (WHERE s.signal = 'respiration')              AS mean_respiration,
    MAX(s.last_value)     FILTER (WHERE s.signal = 'respiration')              AS last_respiration,
    MAX(s.slope_per_hour) FILTER (WHERE s.signal = 'respiration')              AS slope_respiration
FROM cohort c
LEFT JOIN vital_stats s ON s.stay_id = c.stay_id
GROUP BY c.stay_id;

-- Device presence. D4: whether the device produced a reading INSIDE the window,
-- never whether it produced one at any point in the stay. An arterial line
-- inserted on day three says nothing about the patient on day one, and reading
-- `vital_window` rather than the raw table is what makes that structural rather
-- than remembered. Boundary rung 4 tests it.
CREATE OR REPLACE TEMP VIEW device_features AS
SELECT
    c.stay_id,
    COUNT(*) FILTER (WHERE v.signal IN ('systemicsystolic'))                > 0 AS has_arterial_line,
    COUNT(*) FILTER (WHERE v.signal IN ('cvp'))                             > 0 AS has_central_line,
    COUNT(*) FILTER (WHERE v.signal IN ('pasystolic'))                      > 0 AS has_pa_catheter,
    COUNT(*) FILTER (WHERE v.signal IN ('icp'))                             > 0 AS has_icp_monitor,
    COUNT(*) FILTER (WHERE v.signal IN ('st1', 'st2', 'st3'))               > 0 AS has_st_monitoring
FROM cohort c
LEFT JOIN vital_window v ON v.stay_id = c.stay_id
GROUP BY c.stay_id;

-- Coverage for every signal the window view carries, dense and thin alike.
-- The thin ones are the evidence for D4: a column with seven real values is not
-- a feature, but the fact that a probe was in place is.
CREATE OR REPLACE TEMP VIEW vital_coverage AS
SELECT
    signal,
    COUNT(*)                        AS stays,
    SUM(readings_per_stay)          AS readings,
    MEDIAN(readings_per_stay)       AS median_readings_per_stay,
    COUNT(*) FILTER (WHERE readings_per_stay >= 2) AS stays_with_two_or_more
FROM (
    SELECT stay_id, signal, COUNT(*) AS readings_per_stay
    FROM vital_window GROUP BY stay_id, signal
)
GROUP BY signal
ORDER BY stays DESC;
