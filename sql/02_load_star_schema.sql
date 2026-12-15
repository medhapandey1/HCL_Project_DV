-- =============================================================================
-- 02_load_star_schema.sql
-- Oracle Database (12c+) Idempotent Dimension Seeding & Fact Load from stg_loan_clean
-- Aligns with status mapping, income bands, and origination risk rules in
-- docs/problem_and_kpis.md
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Seed dim_income_band (Static Conformed Dimension)
-- -----------------------------------------------------------------------------
MERGE INTO dim_income_band tgt
USING (
    SELECT 'UNDER_40K'       AS income_band_code, 'Under $40k'        AS income_band_label, NULL     AS min_income_usd, 40000    AS max_income_usd, 1 AS sort_order FROM DUAL UNION ALL
    SELECT '40K_70K'         AS income_band_code, '$40k - <$70k'      AS income_band_label, 40000    AS min_income_usd, 70000    AS max_income_usd, 2 AS sort_order FROM DUAL UNION ALL
    SELECT '70K_100K'        AS income_band_code, '$70k - <$100k'     AS income_band_label, 70000    AS min_income_usd, 100000   AS max_income_usd, 3 AS sort_order FROM DUAL UNION ALL
    SELECT '100K_150K'       AS income_band_code, '$100k - <$150k'    AS income_band_label, 100000   AS min_income_usd, 150000   AS max_income_usd, 4 AS sort_order FROM DUAL UNION ALL
    SELECT '150K_PLUS'       AS income_band_code, '$150k+'            AS income_band_label, 150000   AS min_income_usd, NULL     AS max_income_usd, 5 AS sort_order FROM DUAL UNION ALL
    SELECT 'MISSING_INVALID' AS income_band_code, 'Missing / Invalid' AS income_band_label, NULL     AS min_income_usd, NULL     AS max_income_usd, 6 AS sort_order FROM DUAL
) src
ON (tgt.income_band_code = src.income_band_code)
WHEN MATCHED THEN
    UPDATE SET
        tgt.income_band_label = src.income_band_label,
        tgt.min_income_usd    = src.min_income_usd,
        tgt.max_income_usd    = src.max_income_usd,
        tgt.sort_order        = src.sort_order
WHEN NOT MATCHED THEN
    INSERT (income_band_code, income_band_label, min_income_usd, max_income_usd, sort_order)
    VALUES (src.income_band_code, src.income_band_label, src.min_income_usd, src.max_income_usd, src.sort_order);

-- -----------------------------------------------------------------------------
-- 2. Seed & Refresh dim_grade (A1..G5 + UNKNOWN + Any Staging Sub-Grades)
-- -----------------------------------------------------------------------------
MERGE INTO dim_grade tgt
USING (
    WITH letters AS (
        SELECT 'A' AS grade, 1 AS g_ord FROM DUAL UNION ALL
        SELECT 'B' AS grade, 2 AS g_ord FROM DUAL UNION ALL
        SELECT 'C' AS grade, 3 AS g_ord FROM DUAL UNION ALL
        SELECT 'D' AS grade, 4 AS g_ord FROM DUAL UNION ALL
        SELECT 'E' AS grade, 5 AS g_ord FROM DUAL UNION ALL
        SELECT 'F' AS grade, 6 AS g_ord FROM DUAL UNION ALL
        SELECT 'G' AS grade, 7 AS g_ord FROM DUAL
    ),
    nums AS (
        SELECT LEVEL AS n FROM DUAL CONNECT BY LEVEL <= 5
    ),
    std_grades AS (
        SELECT
            l.grade,
            l.grade || TO_CHAR(n.n) AS sub_grade,
            l.g_ord AS grade_sort_order,
            (l.g_ord * 10) + n.n AS sub_grade_sort_order
        FROM letters l
        CROSS JOIN nums n
        UNION ALL
        SELECT 'UNKNOWN', 'UNKNOWN', 99, 999 FROM DUAL
    ),
    stg_grades AS (
        SELECT
            MAX(COALESCE(UPPER(TRIM(grade)), 'UNKNOWN')) AS grade,
            COALESCE(UPPER(TRIM(sub_grade)), UPPER(TRIM(grade)), 'UNKNOWN') AS sub_grade
        FROM stg_loan_clean
        GROUP BY COALESCE(UPPER(TRIM(sub_grade)), UPPER(TRIM(grade)), 'UNKNOWN')
    )
    SELECT
        sg.grade,
        sg.sub_grade,
        COALESCE(
            std.grade_sort_order,
            CASE sg.grade
                WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 WHEN 'D' THEN 4
                WHEN 'E' THEN 5 WHEN 'F' THEN 6 WHEN 'G' THEN 7 ELSE 99
            END
        ) AS grade_sort_order,
        COALESCE(std.sub_grade_sort_order, 998) AS sub_grade_sort_order
    FROM (
        SELECT grade, sub_grade FROM std_grades
        UNION ALL
        SELECT stg.grade, stg.sub_grade
        FROM stg_grades stg
        WHERE NOT EXISTS (
            SELECT 1 FROM std_grades std0 WHERE std0.sub_grade = stg.sub_grade
        )
    ) sg
    LEFT JOIN std_grades std
        ON sg.sub_grade = std.sub_grade
) src
ON (tgt.sub_grade = src.sub_grade)
WHEN MATCHED THEN
    UPDATE SET
        tgt.grade                = src.grade,
        tgt.grade_sort_order     = src.grade_sort_order,
        tgt.sub_grade_sort_order = src.sub_grade_sort_order
WHEN NOT MATCHED THEN
    INSERT (grade, sub_grade, grade_sort_order, sub_grade_sort_order)
    VALUES (src.grade, src.sub_grade, src.grade_sort_order, src.sub_grade_sort_order);

-- -----------------------------------------------------------------------------
-- 3. Seed & Refresh dim_purpose (Unknown + Distinct Staging Purposes)
-- -----------------------------------------------------------------------------
MERGE INTO dim_purpose tgt
USING (
    WITH raw_purposes AS (
        SELECT 'unknown' AS purpose_code FROM DUAL
        UNION
        SELECT DISTINCT
            COALESCE(
                LOWER(REGEXP_REPLACE(TRIM(purpose), '\s+', '_')),
                'unknown'
            ) AS purpose_code
        FROM stg_loan_clean
    )
    SELECT
        purpose_code,
        CASE purpose_code
            WHEN 'unknown' THEN 'Unknown'
            ELSE INITCAP(REPLACE(purpose_code, '_', ' '))
        END AS purpose_label,
        CASE
            WHEN purpose_code IN ('debt_consolidation', 'credit_card')
                THEN 'Debt Refinancing'
            WHEN purpose_code IN ('home_improvement', 'house', 'moving')
                THEN 'Housing & Home'
            WHEN purpose_code IN ('small_business', 'educational', 'renewable_energy')
                THEN 'Business & Education'
            WHEN purpose_code IN ('major_purchase', 'car', 'medical', 'vacation', 'wedding')
                THEN 'Personal & Major Purchase'
            ELSE 'Other / Unknown'
        END AS purpose_category
    FROM raw_purposes
) src
ON (tgt.purpose_code = src.purpose_code)
WHEN MATCHED THEN
    UPDATE SET
        tgt.purpose_label    = src.purpose_label,
        tgt.purpose_category = src.purpose_category
WHEN NOT MATCHED THEN
    INSERT (purpose_code, purpose_label, purpose_category)
    VALUES (src.purpose_code, src.purpose_label, src.purpose_category);

-- -----------------------------------------------------------------------------
-- 4. Seed & Refresh dim_date (-1 Unknown + Monthly Calendar Spine Across Staging)
-- -----------------------------------------------------------------------------
MERGE INTO dim_date tgt
USING (
    WITH date_bounds AS (
        SELECT
            TRUNC(MIN(issue_date), 'MM') AS min_dt,
            TRUNC(MAX(issue_date), 'MM') AS max_dt
        FROM stg_loan_clean
        WHERE issue_date IS NOT NULL
    ),
    month_spine AS (
        SELECT
            ADD_MONTHS(min_dt, LEVEL - 1) AS dt
        FROM date_bounds
        WHERE min_dt IS NOT NULL AND max_dt IS NOT NULL
        CONNECT BY ADD_MONTHS(min_dt, LEVEL - 1) <= max_dt
    )
    SELECT
        -1             AS date_key,
        CAST(NULL AS DATE)   AS full_date,
        CAST(NULL AS NUMBER) AS year_num,
        CAST(NULL AS NUMBER) AS quarter_num,
        'Unknown'      AS year_quarter,
        CAST(NULL AS NUMBER) AS month_num,
        'Unknown'      AS month_name,
        'Unk'          AS month_short,
        'Unknown'      AS year_month,
        'Unknown'      AS vintage_label
    FROM DUAL
    UNION ALL
    SELECT
        TO_NUMBER(TO_CHAR(dt, 'YYYYMMDD')) AS date_key,
        dt                                 AS full_date,
        EXTRACT(YEAR FROM dt)              AS year_num,
        TO_NUMBER(TO_CHAR(dt, 'Q'))        AS quarter_num,
        TO_CHAR(dt, 'YYYY') || '-Q' || TO_CHAR(dt, 'Q') AS year_quarter,
        EXTRACT(MONTH FROM dt)             AS month_num,
        TRIM(TO_CHAR(dt, 'Month', 'NLS_DATE_LANGUAGE=ENGLISH')) AS month_name,
        TRIM(TO_CHAR(dt, 'Mon', 'NLS_DATE_LANGUAGE=ENGLISH'))   AS month_short,
        TO_CHAR(dt, 'YYYY-MM')             AS year_month,
        TO_CHAR(dt, 'YYYY-MM')             AS vintage_label
    FROM month_spine
) src
ON (tgt.date_key = src.date_key)
WHEN MATCHED THEN
    UPDATE SET
        tgt.full_date     = src.full_date,
        tgt.year_num      = src.year_num,
        tgt.quarter_num   = src.quarter_num,
        tgt.year_quarter  = src.year_quarter,
        tgt.month_num     = src.month_num,
        tgt.month_name    = src.month_name,
        tgt.month_short   = src.month_short,
        tgt.year_month    = src.year_month,
        tgt.vintage_label = src.vintage_label
WHEN NOT MATCHED THEN
    INSERT (
        date_key, full_date, year_num, quarter_num, year_quarter,
        month_num, month_name, month_short, year_month, vintage_label
    )
    VALUES (
        src.date_key, src.full_date, src.year_num, src.quarter_num, src.year_quarter,
        src.month_num, src.month_name, src.month_short, src.year_month, src.vintage_label
    );

-- -----------------------------------------------------------------------------
-- 5. Quarantine Null or Unrecognized Loan Statuses Before Fact Load
-- -----------------------------------------------------------------------------
INSERT INTO stg_loan_quarantine (loan_id, loan_status_raw, quarantine_reason)
SELECT
    s.loan_id,
    s.loan_status_raw,
    'Unrecognized or NULL loan_status_raw'
FROM stg_loan_clean s
WHERE NVL(
    UPPER(REGEXP_REPLACE(REGEXP_REPLACE(TRIM(s.loan_status_raw), '\s+', ' '), '\s*:\s*', ':')),
    '__NULL__'
) NOT IN (
    'FULLY PAID',
    'CHARGED OFF',
    'DEFAULT',
    'DOES NOT MEET THE CREDIT POLICY. STATUS:FULLY PAID',
    'DOES NOT MEET THE CREDIT POLICY. STATUS:CHARGED OFF',
    'CURRENT',
    'IN GRACE PERIOD',
    'LATE (16-30 DAYS)',
    'LATE (31-120 DAYS)',
    'ISSUED'
);

-- -----------------------------------------------------------------------------
-- 6. Merge Validated Loans into fact_loan
-- -----------------------------------------------------------------------------
MERGE INTO fact_loan tgt
USING (
    WITH normalized AS (
        SELECT
            s.*,
            UPPER(REGEXP_REPLACE(REGEXP_REPLACE(TRIM(s.loan_status_raw), '\s+', ' '), '\s*:\s*', ':')) AS status_norm,
            COALESCE(TO_NUMBER(TO_CHAR(TRUNC(s.issue_date, 'MM'), 'YYYYMMDD')), -1) AS calc_date_key,
            COALESCE(UPPER(TRIM(s.sub_grade)), UPPER(TRIM(s.grade)), 'UNKNOWN') AS calc_sub_grade,
            COALESCE(LOWER(REGEXP_REPLACE(TRIM(s.purpose), '\s+', '_')), 'unknown') AS calc_purpose_code,
            CASE
                WHEN s.annual_income IS NULL OR s.annual_income <= 0 THEN 'MISSING_INVALID'
                WHEN s.annual_income < 40000  THEN 'UNDER_40K'
                WHEN s.annual_income < 70000  THEN '40K_70K'
                WHEN s.annual_income < 100000 THEN '70K_100K'
                WHEN s.annual_income < 150000 THEN '100K_150K'
                ELSE '150K_PLUS'
            END AS calc_income_band_code
        FROM stg_loan_clean s
    ),
    classified AS (
        SELECT
            n.*,
            -- Variant status mapping (docs/problem_and_kpis.md Section 2.3)
            CASE n.status_norm
                WHEN 'FULLY PAID' THEN 'Fully Paid'
                WHEN 'DOES NOT MEET THE CREDIT POLICY. STATUS:FULLY PAID' THEN 'Fully Paid (Policy Exception)'
                WHEN 'CHARGED OFF' THEN 'Charged Off'
                WHEN 'DEFAULT' THEN 'Default'
                WHEN 'DOES NOT MEET THE CREDIT POLICY. STATUS:CHARGED OFF' THEN 'Charged Off (Policy Exception)'
                WHEN 'CURRENT' THEN 'Current'
                WHEN 'IN GRACE PERIOD' THEN 'In Grace Period'
                WHEN 'LATE (16-30 DAYS)' THEN 'Late (16-30 days)'
                WHEN 'LATE (31-120 DAYS)' THEN 'Late (31-120 days)'
                WHEN 'ISSUED' THEN 'Issued'
                ELSE NULL
            END AS loan_status_std,
            CASE
                WHEN n.status_norm IN (
                    'FULLY PAID',
                    'CHARGED OFF',
                    'DEFAULT',
                    'DOES NOT MEET THE CREDIT POLICY. STATUS:FULLY PAID',
                    'DOES NOT MEET THE CREDIT POLICY. STATUS:CHARGED OFF'
                ) THEN 1
                ELSE 0
            END AS is_resolved,
            CASE
                WHEN n.status_norm IN (
                    'CHARGED OFF',
                    'DEFAULT',
                    'DOES NOT MEET THE CREDIT POLICY. STATUS:CHARGED OFF'
                ) THEN 1
                WHEN n.status_norm IN (
                    'FULLY PAID',
                    'DOES NOT MEET THE CREDIT POLICY. STATUS:FULLY PAID'
                ) THEN 0
                ELSE NULL
            END AS is_default,
            CASE
                WHEN n.status_norm IN (
                    'DOES NOT MEET THE CREDIT POLICY. STATUS:FULLY PAID',
                    'DOES NOT MEET THE CREDIT POLICY. STATUS:CHARGED OFF'
                ) THEN 0
                ELSE 1
            END AS credit_policy_met,
            CASE
                WHEN n.annual_income > 0 AND n.funded_amount IS NOT NULL
                    THEN ROUND(n.funded_amount / n.annual_income, 4)
                ELSE NULL
            END AS lti_ratio,
            -- Deterministic Origination-Time Risk Band (docs/problem_and_kpis.md Section 6.2)
            CASE
                -- Tier 1: High Risk
                WHEN n.grade IS NULL
                  OR UPPER(TRIM(n.grade)) NOT IN ('A', 'B', 'C', 'D', 'E', 'F', 'G')
                  OR (n.fico_orig_low IS NULL AND EXISTS (SELECT 1 FROM stg_loan_clean x WHERE x.fico_orig_low IS NOT NULL))
                    THEN 'High'
                WHEN UPPER(TRIM(n.grade)) IN ('E', 'F', 'G')
                    THEN 'High'
                WHEN UPPER(TRIM(n.grade)) = 'D'
                 AND (n.term_months = 60 OR n.dti >= 25 OR n.dti IS NULL OR n.fico_orig_low < 680)
                    THEN 'High'
                WHEN n.fico_orig_low < 660
                    THEN 'High'
                WHEN n.dti >= 35
                  OR (n.dti IS NULL AND UPPER(TRIM(n.grade)) NOT IN ('A', 'B'))
                    THEN 'High'
                WHEN (NVL(n.delinq_2yrs, 0) >= 2 OR NVL(n.pub_rec, 0) >= 1)
                 AND UPPER(TRIM(n.grade)) IN ('C', 'D', 'E', 'F', 'G')
                    THEN 'High'
                -- Tier 2: Medium Risk
                WHEN UPPER(TRIM(n.grade)) IN ('C', 'D')
                    THEN 'Medium'
                WHEN UPPER(TRIM(n.grade)) = 'B'
                 AND (
                     n.term_months = 60
                     OR n.dti >= 20
                     OR n.dti IS NULL
                     OR n.fico_orig_low < 700
                     OR NVL(n.delinq_2yrs, 0) >= 1
                 )
                    THEN 'Medium'
                WHEN n.fico_orig_low >= 660 AND n.fico_orig_low < 700
                    THEN 'Medium'
                WHEN n.dti >= 20 AND n.dti < 35
                    THEN 'Medium'
                WHEN NVL(n.delinq_2yrs, 0) >= 1
                  OR NVL(n.inq_last_6mths, 0) >= 3
                  OR NVL(n.pub_rec, 0) >= 1
                    THEN 'Medium'
                -- Tier 3: Low Risk
                ELSE 'Low'
            END AS risk_band
        FROM normalized n
        WHERE n.status_norm IN (
            'FULLY PAID',
            'CHARGED OFF',
            'DEFAULT',
            'DOES NOT MEET THE CREDIT POLICY. STATUS:FULLY PAID',
            'DOES NOT MEET THE CREDIT POLICY. STATUS:CHARGED OFF',
            'CURRENT',
            'IN GRACE PERIOD',
            'LATE (16-30 DAYS)',
            'LATE (31-120 DAYS)',
            'ISSUED'
        )
    )
    SELECT
        c.loan_id,
        dd.date_key        AS issue_date_key,
        dg.grade_key,
        dp.purpose_key,
        di.income_band_key,
        c.term_months,
        UPPER(TRIM(c.home_ownership))      AS home_ownership,
        TRIM(c.verification_status)        AS verification_status,
        c.emp_length_years,
        UPPER(TRIM(c.addr_state))          AS addr_state,
        TRIM(c.application_type)           AS application_type,
        c.credit_policy_met,
        c.loan_amount,
        c.funded_amount,
        c.int_rate,
        c.installment,
        c.annual_income,
        c.dti,
        c.lti_ratio,
        c.fico_orig_low,
        c.fico_orig_high,
        c.delinq_2yrs,
        c.pub_rec,
        c.inq_last_6mths,
        c.risk_band,
        c.loan_status_raw,
        c.loan_status_std,
        c.is_resolved,
        c.is_default,
        c.principal_repaid,
        c.recoveries,
        CASE
            WHEN c.is_resolved = 1 THEN
                GREATEST(0, NVL(c.funded_amount, 0) - NVL(c.principal_repaid, 0) - NVL(c.recoveries, 0))
            ELSE NULL
        END AS net_principal_loss
    FROM classified c
    JOIN dim_date dd
        ON dd.date_key = c.calc_date_key
    JOIN dim_grade dg
        ON dg.sub_grade = c.calc_sub_grade
    JOIN dim_purpose dp
        ON dp.purpose_code = c.calc_purpose_code
    JOIN dim_income_band di
        ON di.income_band_code = c.calc_income_band_code
) src
ON (tgt.loan_id = src.loan_id)
WHEN MATCHED THEN
    UPDATE SET
        tgt.issue_date_key      = src.issue_date_key,
        tgt.grade_key           = src.grade_key,
        tgt.purpose_key         = src.purpose_key,
        tgt.income_band_key     = src.income_band_key,
        tgt.term_months         = src.term_months,
        tgt.home_ownership      = src.home_ownership,
        tgt.verification_status = src.verification_status,
        tgt.emp_length_years    = src.emp_length_years,
        tgt.addr_state          = src.addr_state,
        tgt.application_type    = src.application_type,
        tgt.credit_policy_met   = src.credit_policy_met,
        tgt.loan_amount         = src.loan_amount,
        tgt.funded_amount       = src.funded_amount,
        tgt.int_rate            = src.int_rate,
        tgt.installment         = src.installment,
        tgt.annual_income       = src.annual_income,
        tgt.dti                 = src.dti,
        tgt.lti_ratio           = src.lti_ratio,
        tgt.fico_orig_low       = src.fico_orig_low,
        tgt.fico_orig_high      = src.fico_orig_high,
        tgt.delinq_2yrs         = src.delinq_2yrs,
        tgt.pub_rec             = src.pub_rec,
        tgt.inq_last_6mths      = src.inq_last_6mths,
        tgt.risk_band           = src.risk_band,
        tgt.loan_status_raw     = src.loan_status_raw,
        tgt.loan_status_std     = src.loan_status_std,
        tgt.is_resolved         = src.is_resolved,
        tgt.is_default          = src.is_default,
        tgt.principal_repaid    = src.principal_repaid,
        tgt.recoveries          = src.recoveries,
        tgt.net_principal_loss  = src.net_principal_loss,
        tgt.loaded_at_utc       = SYSTIMESTAMP
WHEN NOT MATCHED THEN
    INSERT (
        loan_id, issue_date_key, grade_key, purpose_key, income_band_key,
        term_months, home_ownership, verification_status, emp_length_years,
        addr_state, application_type, credit_policy_met,
        loan_amount, funded_amount, int_rate, installment,
        annual_income, dti, lti_ratio, fico_orig_low, fico_orig_high,
        delinq_2yrs, pub_rec, inq_last_6mths, risk_band,
        loan_status_raw, loan_status_std, is_resolved, is_default,
        principal_repaid, recoveries, net_principal_loss
    )
    VALUES (
        src.loan_id, src.issue_date_key, src.grade_key, src.purpose_key, src.income_band_key,
        src.term_months, src.home_ownership, src.verification_status, src.emp_length_years,
        src.addr_state, src.application_type, src.credit_policy_met,
        src.loan_amount, src.funded_amount, src.int_rate, src.installment,
        src.annual_income, src.dti, src.lti_ratio, src.fico_orig_low, src.fico_orig_high,
        src.delinq_2yrs, src.pub_rec, src.inq_last_6mths, src.risk_band,
        src.loan_status_raw, src.loan_status_std, src.is_resolved, src.is_default,
        src.principal_repaid, src.recoveries, src.net_principal_loss
    );

COMMIT;
