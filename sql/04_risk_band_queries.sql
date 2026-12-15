-- =============================================================================
-- 04_risk_band_queries.sql
-- Oracle Database (12c+) Risk-Band Analysis & Empirical Validation Queries
-- All risk-band derivations use ONLY information known at loan issuance.
-- =============================================================================

-- -----------------------------------------------------------------------------
-- Query 1: Portfolio Performance & Monotonicity Check Across Risk Bands
-- Verifies population share, default rates, loss rates, and weighted pricing
-- across Low / Medium / High on resolved loans.
-- -----------------------------------------------------------------------------
SELECT
    risk_band_sort_order,
    risk_band,
    resolved_loans,
    ROUND(loan_share * 100, 2)             AS loan_share_pct,
    ROUND(total_funded, 2)                 AS total_funded_usd,
    ROUND(exposure_share * 100, 2)         AS exposure_share_pct,
    default_count,
    ROUND(default_rate_count * 100, 2)     AS default_rate_count_pct,
    ROUND(default_rate_dollar * 100, 2)    AS default_rate_dollar_pct,
    ROUND(weighted_avg_int_rate * 100, 2)  AS weighted_avg_int_rate_pct,
    ROUND(total_net_principal_loss, 2)     AS total_net_loss_usd,
    ROUND(net_loss_rate * 100, 2)          AS net_loss_rate_pct,
    ROUND(loss_severity * 100, 2)          AS loss_severity_pct
FROM vw_kpi_by_risk_band
ORDER BY risk_band_sort_order;

-- -----------------------------------------------------------------------------
-- Query 2: Dynamic Origination-Time Risk-Band Audit (Stored vs. Recomputed)
-- Recomputes Low/Medium/High directly from origination attributes and flags
-- any discrepancy with fact_loan.risk_band.
-- -----------------------------------------------------------------------------
WITH recomputed AS (
    SELECT
        f.loan_id,
        f.risk_band AS stored_risk_band,
        CASE
            -- Tier 1: High Risk
            WHEN g.grade IS NULL
              OR g.grade NOT IN ('A', 'B', 'C', 'D', 'E', 'F', 'G')
              OR (f.fico_orig_low IS NULL AND EXISTS (SELECT 1 FROM fact_loan x WHERE x.fico_orig_low IS NOT NULL))
                THEN 'High'
            WHEN g.grade IN ('E', 'F', 'G')
                THEN 'High'
            WHEN g.grade = 'D'
             AND (f.term_months = 60 OR f.dti >= 25 OR f.dti IS NULL OR f.fico_orig_low < 680)
                THEN 'High'
            WHEN f.fico_orig_low < 660
                THEN 'High'
            WHEN f.dti >= 35
              OR (f.dti IS NULL AND g.grade NOT IN ('A', 'B'))
                THEN 'High'
            WHEN (NVL(f.delinq_2yrs, 0) >= 2 OR NVL(f.pub_rec, 0) >= 1)
             AND g.grade IN ('C', 'D', 'E', 'F', 'G')
                THEN 'High'
            -- Tier 2: Medium Risk
            WHEN g.grade IN ('C', 'D')
                THEN 'Medium'
            WHEN g.grade = 'B'
             AND (
                 f.term_months = 60
                 OR f.dti >= 20
                 OR f.dti IS NULL
                 OR f.fico_orig_low < 700
                 OR NVL(f.delinq_2yrs, 0) >= 1
             )
                THEN 'Medium'
            WHEN f.fico_orig_low >= 660 AND f.fico_orig_low < 700
                THEN 'Medium'
            WHEN f.dti >= 20 AND f.dti < 35
                THEN 'Medium'
            WHEN NVL(f.delinq_2yrs, 0) >= 1
              OR NVL(f.inq_last_6mths, 0) >= 3
              OR NVL(f.pub_rec, 0) >= 1
                THEN 'Medium'
            -- Tier 3: Low Risk
            ELSE 'Low'
        END AS recomputed_risk_band
    FROM fact_loan f
    JOIN dim_grade g
        ON f.grade_key = g.grade_key
)
SELECT
    stored_risk_band,
    recomputed_risk_band,
    COUNT(*) AS loan_count
FROM recomputed
WHERE stored_risk_band != recomputed_risk_band
GROUP BY stored_risk_band, recomputed_risk_band;

-- -----------------------------------------------------------------------------
-- Query 3: Risk Band x Income Band Matrix (Resolved Loans)
-- Evaluates default rate and exposure across borrower income and risk tiers.
-- -----------------------------------------------------------------------------
SELECT
    income_band_sort_order,
    income_band_label,
    risk_band_sort_order,
    risk_band,
    COUNT(*)                                                        AS resolved_loans,
    ROUND(SUM(funded_amount), 2)                                    AS total_funded_usd,
    SUM(is_default)                                                 AS default_count,
    ROUND(SUM(is_default) / NULLIF(COUNT(*), 0) * 100, 2)           AS default_rate_count_pct,
    ROUND(
        SUM(CASE WHEN is_default = 1 THEN funded_amount ELSE 0 END)
        / NULLIF(SUM(funded_amount), 0) * 100,
        2
    )                                                               AS default_rate_dollar_pct,
    ROUND(AVG(lti_ratio), 4)                                        AS avg_lti_ratio
FROM vw_loan_resolved
GROUP BY
    income_band_sort_order,
    income_band_label,
    risk_band_sort_order,
    risk_band
ORDER BY
    income_band_sort_order,
    risk_band_sort_order;

-- -----------------------------------------------------------------------------
-- Query 4: Risk Band x Credit Grade x Loan Term Breakdown (Resolved Loans)
-- Shows how term (36 vs 60 months) and grade interact within each risk band.
-- -----------------------------------------------------------------------------
SELECT
    risk_band_sort_order,
    risk_band,
    grade,
    term_months,
    COUNT(*)                                                        AS resolved_loans,
    ROUND(SUM(funded_amount), 2)                                    AS total_funded_usd,
    ROUND(SUM(is_default) / NULLIF(COUNT(*), 0) * 100, 2)           AS default_rate_count_pct,
    ROUND(
        SUM(funded_amount * int_rate) / NULLIF(SUM(funded_amount), 0) * 100,
        2
    )                                                               AS weighted_avg_int_rate_pct
FROM vw_loan_resolved
GROUP BY
    risk_band_sort_order,
    risk_band,
    grade,
    term_months
ORDER BY
    risk_band_sort_order,
    grade,
    term_months;

-- -----------------------------------------------------------------------------
-- Query 5: Risk-Band Trend by Origination Year & Credit Policy Status
-- Separates standard-policy loans (credit_policy_met = 1) from policy-exception
-- loans (credit_policy_met = 0) across origination years.
-- -----------------------------------------------------------------------------
SELECT
    issue_year,
    credit_policy_met,
    risk_band_sort_order,
    risk_band,
    COUNT(*)                                                        AS resolved_loans,
    SUM(is_default)                                                 AS default_count,
    ROUND(SUM(is_default) / NULLIF(COUNT(*), 0) * 100, 2)           AS default_rate_count_pct,
    ROUND(
        SUM(net_principal_loss) / NULLIF(SUM(funded_amount), 0) * 100,
        2
    )                                                               AS net_loss_rate_pct
FROM vw_loan_resolved
GROUP BY
    issue_year,
    credit_policy_met,
    risk_band_sort_order,
    risk_band
ORDER BY
    issue_year,
    credit_policy_met DESC,
    risk_band_sort_order;

-- -----------------------------------------------------------------------------
-- Query 6: Origination Rule-Trigger Diagnostics (High-Risk Trigger Frequency)
-- Quantifies which origination conditions trigger High Risk (non-exclusive flags)
-- and their standalone observed default rates on resolved loans.
-- -----------------------------------------------------------------------------
WITH trigger_flags AS (
    SELECT
        loan_id,
        is_default,
        funded_amount,
        CASE WHEN grade IS NULL OR grade NOT IN ('A','B','C','D','E','F','G') OR (fico_orig_low IS NULL AND EXISTS (SELECT 1 FROM fact_loan x WHERE x.fico_orig_low IS NOT NULL)) THEN 1 ELSE 0 END AS trg_missing_core,
        CASE WHEN grade IN ('E','F','G') THEN 1 ELSE 0 END AS trg_grade_efg,
        CASE WHEN grade = 'D' AND (term_months = 60 OR dti >= 25 OR dti IS NULL OR fico_orig_low < 680) THEN 1 ELSE 0 END AS trg_grade_d_stretched,
        CASE WHEN fico_orig_low < 660 THEN 1 ELSE 0 END AS trg_low_fico,
        CASE WHEN dti >= 35 OR (dti IS NULL AND grade NOT IN ('A','B')) THEN 1 ELSE 0 END AS trg_high_dti,
        CASE WHEN (NVL(delinq_2yrs, 0) >= 2 OR NVL(pub_rec, 0) >= 1) AND grade IN ('C','D','E','F','G') THEN 1 ELSE 0 END AS trg_derog_stress
    FROM vw_loan_resolved
    WHERE risk_band = 'High'
)
SELECT 'Missing Grade or FICO' AS trigger_rule,
       SUM(trg_missing_core) AS triggered_loans,
       ROUND(SUM(CASE WHEN trg_missing_core = 1 THEN is_default ELSE 0 END) / NULLIF(SUM(trg_missing_core), 0) * 100, 2) AS default_rate_pct
FROM trigger_flags
UNION ALL
SELECT 'Grade E, F, or G',
       SUM(trg_grade_efg),
       ROUND(SUM(CASE WHEN trg_grade_efg = 1 THEN is_default ELSE 0 END) / NULLIF(SUM(trg_grade_efg), 0) * 100, 2)
FROM trigger_flags
UNION ALL
SELECT 'Grade D (60m / DTI>=25 / FICO<680)',
       SUM(trg_grade_d_stretched),
       ROUND(SUM(CASE WHEN trg_grade_d_stretched = 1 THEN is_default ELSE 0 END) / NULLIF(SUM(trg_grade_d_stretched), 0) * 100, 2)
FROM trigger_flags
UNION ALL
SELECT 'Origination FICO < 660',
       SUM(trg_low_fico),
       ROUND(SUM(CASE WHEN trg_low_fico = 1 THEN is_default ELSE 0 END) / NULLIF(SUM(trg_low_fico), 0) * 100, 2)
FROM trigger_flags
UNION ALL
SELECT 'DTI >= 35% (or NULL outside A/B)',
       SUM(trg_high_dti),
       ROUND(SUM(CASE WHEN trg_high_dti = 1 THEN is_default ELSE 0 END) / NULLIF(SUM(trg_high_dti), 0) * 100, 2)
FROM trigger_flags
UNION ALL
SELECT 'Delinq>=2 or PubRec>=1 with Grade C-G',
       SUM(trg_derog_stress),
       ROUND(SUM(CASE WHEN trg_derog_stress = 1 THEN is_default ELSE 0 END) / NULLIF(SUM(trg_derog_stress), 0) * 100, 2)
FROM trigger_flags;
