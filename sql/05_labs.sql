-- Laboratory features. Plan 02, decisions D1 and D2.
--
-- One value and one flag per test, not five aggregates. 68.2% of the
-- stay-and-test pairs inside the window hold exactly one result, so a first, a
-- last, a minimum and a maximum would be four copies of the same number and the
-- slope would be undefined. The measurement is in reports/feature-audit.json.
--
-- The 18 tests below are the ones at least 70% of the cohort has. They are also
-- listed in contract.LAB_FEATURES, and tests/test_features.py asserts the two
-- agree -- the same arrangement the gates use, for the same reason: a list that
-- lives in one place drifts silently, and a list that lives in two cannot.
--
-- "Measured" means at least one NUMERIC result inside the window. A result
-- recorded as text leaves the value NULL and the flag follows it, so the two can
-- never disagree; tests/test_features.py checks that property on every column.
--
-- Runs after 04_window.sql, which defines `lab_window`.

-- The last result inside the window, per stay and test. A tie on the offset is
-- broken by the larger value, so the answer never depends on row order.
CREATE OR REPLACE TEMP VIEW lab_last AS
SELECT stay_id, labname, value AS last_value
FROM (
    SELECT
        stay_id,
        labname,
        value,
        ROW_NUMBER() OVER (
            PARTITION BY stay_id, labname
            ORDER BY offset_minutes DESC, value DESC
        ) AS rank_in_window
    FROM lab_window
    WHERE value IS NOT NULL
)
WHERE rank_in_window = 1;

CREATE OR REPLACE TEMP VIEW lab_features AS
SELECT
    c.stay_id,
    MAX(l.last_value) FILTER (WHERE l.labname = 'sodium')                AS last_sodium,
    COUNT(*) FILTER (WHERE l.labname = 'sodium') > 0                       AS measured_sodium,
    MAX(l.last_value) FILTER (WHERE l.labname = 'BUN')                   AS last_bun,
    COUNT(*) FILTER (WHERE l.labname = 'BUN') > 0                          AS measured_bun,
    MAX(l.last_value) FILTER (WHERE l.labname = 'creatinine')            AS last_creatinine,
    COUNT(*) FILTER (WHERE l.labname = 'creatinine') > 0                   AS measured_creatinine,
    MAX(l.last_value) FILTER (WHERE l.labname = 'glucose')               AS last_glucose,
    COUNT(*) FILTER (WHERE l.labname = 'glucose') > 0                      AS measured_glucose,
    MAX(l.last_value) FILTER (WHERE l.labname = 'potassium')             AS last_potassium,
    COUNT(*) FILTER (WHERE l.labname = 'potassium') > 0                    AS measured_potassium,
    MAX(l.last_value) FILTER (WHERE l.labname = 'chloride')              AS last_chloride,
    COUNT(*) FILTER (WHERE l.labname = 'chloride') > 0                     AS measured_chloride,
    MAX(l.last_value) FILTER (WHERE l.labname = 'calcium')               AS last_calcium,
    COUNT(*) FILTER (WHERE l.labname = 'calcium') > 0                      AS measured_calcium,
    MAX(l.last_value) FILTER (WHERE l.labname = 'Hct')                   AS last_hct,
    COUNT(*) FILTER (WHERE l.labname = 'Hct') > 0                          AS measured_hct,
    MAX(l.last_value) FILTER (WHERE l.labname = 'Hgb')                   AS last_hgb,
    COUNT(*) FILTER (WHERE l.labname = 'Hgb') > 0                          AS measured_hgb,
    MAX(l.last_value) FILTER (WHERE l.labname = 'WBC x 1000')            AS last_wbc_x_1000,
    COUNT(*) FILTER (WHERE l.labname = 'WBC x 1000') > 0                   AS measured_wbc_x_1000,
    MAX(l.last_value) FILTER (WHERE l.labname = 'bicarbonate')           AS last_bicarbonate,
    COUNT(*) FILTER (WHERE l.labname = 'bicarbonate') > 0                  AS measured_bicarbonate,
    MAX(l.last_value) FILTER (WHERE l.labname = 'platelets x 1000')      AS last_platelets_x_1000,
    COUNT(*) FILTER (WHERE l.labname = 'platelets x 1000') > 0             AS measured_platelets_x_1000,
    MAX(l.last_value) FILTER (WHERE l.labname = 'RBC')                   AS last_rbc,
    COUNT(*) FILTER (WHERE l.labname = 'RBC') > 0                          AS measured_rbc,
    MAX(l.last_value) FILTER (WHERE l.labname = 'MCV')                   AS last_mcv,
    COUNT(*) FILTER (WHERE l.labname = 'MCV') > 0                          AS measured_mcv,
    MAX(l.last_value) FILTER (WHERE l.labname = 'MCHC')                  AS last_mchc,
    COUNT(*) FILTER (WHERE l.labname = 'MCHC') > 0                         AS measured_mchc,
    MAX(l.last_value) FILTER (WHERE l.labname = 'MCH')                   AS last_mch,
    COUNT(*) FILTER (WHERE l.labname = 'MCH') > 0                          AS measured_mch,
    MAX(l.last_value) FILTER (WHERE l.labname = 'RDW')                   AS last_rdw,
    COUNT(*) FILTER (WHERE l.labname = 'RDW') > 0                          AS measured_rdw,
    MAX(l.last_value) FILTER (WHERE l.labname = 'anion gap')             AS last_anion_gap,
    COUNT(*) FILTER (WHERE l.labname = 'anion gap') > 0                    AS measured_anion_gap
FROM cohort c
LEFT JOIN lab_last l ON l.stay_id = c.stay_id
GROUP BY c.stay_id;

-- Coverage, for the feature audit. This is the evidence behind D1: the columns
-- above are the tests that clear the threshold, and these are the counts.
CREATE OR REPLACE TEMP VIEW lab_coverage AS
SELECT
    labname,
    COUNT(DISTINCT stay_id)                 AS stays,
    COUNT(*)                                AS results,
    COUNT(*) FILTER (WHERE value IS NULL)   AS non_numeric
FROM lab_window
GROUP BY labname
ORDER BY stays DESC;

-- How many stays hold two or more results of a test: what a minimum, a maximum
-- or a slope would need, and mostly does not have.
CREATE OR REPLACE TEMP VIEW lab_repeatability AS
SELECT
    labname,
    COUNT(*)                                AS stays_with_any,
    COUNT(*) FILTER (WHERE results >= 2)    AS stays_with_two_or_more
FROM (
    SELECT labname, stay_id, COUNT(*) AS results
    FROM lab_window WHERE value IS NOT NULL
    GROUP BY labname, stay_id
)
GROUP BY labname;

-- The finding itself, in one row: how often a cell holds a single result.
CREATE OR REPLACE TEMP VIEW lab_cell_shape AS
SELECT
    COUNT(*)                                AS pairs,
    COUNT(*) FILTER (WHERE results = 1)     AS single_result,
    COUNT(*) FILTER (WHERE results >= 2)    AS two_or_more,
    COUNT(*) FILTER (WHERE results >= 3)    AS three_or_more
FROM (
    SELECT stay_id, labname, COUNT(*) AS results
    FROM lab_window WHERE value IS NOT NULL
    GROUP BY stay_id, labname
);
