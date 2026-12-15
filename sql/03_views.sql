-- =============================================================================
-- 03_views.sql
-- Oracle Database (12c+) Analytical & Power BI Views
-- Implements KPI formulas from docs/problem_and_kpis.md
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Base Resolved-Loan Star-Schema View (Excludes Unresolved Loans)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_loan_resolved AS
SELECT
    f.loan_key,
    f.loan_id,
    f.issue_date_key,
    d.full_date             AS issue_date,
    d.year_num              AS issue_year,
    d.quarter_num           AS issue_quarter,
    d.year_quarter          AS issue_year_quarter,
    d.month_num             AS issue_month,
    d.month_short           AS issue_month_short,
    d.year_month            AS issue_year_month,
    d.vintage_label,
    g.grade_key,
    g.grade,
    g.sub_grade,
    g.grade_sort_order,
    g.sub_grade_sort_order,
    p.purpose_key,
    p.purpose_code,
    p.purpose_label,
    p.purpose_category,
    ib.income_band_key,
    ib.income_band_code,
    ib.income_band_label,
    ib.sort_order           AS income_band_sort_order,
    f.term_months,
    f.home_ownership,
    f.verification_status,
    f.emp_length_years,
    f.addr_state,
    f.application_type,
    f.credit_policy_met,
    f.loan_amount,
    f.funded_amount,
    f.int_rate,
    f.installment,
    f.annual_income,
    f.dti,
    f.lti_ratio,
    f.fico_orig_low,
    f.fico_orig_high,
    f.delinq_2yrs,
    f.pub_rec,
    f.inq_last_6mths,
    f.risk_band,
    CASE f.risk_band
        WHEN 'Low'    THEN 1
        WHEN 'Medium' THEN 2
        WHEN 'High'   THEN 3
        ELSE 99
    END                     AS risk_band_sort_order,
    f.loan_status_raw,
    f.loan_status_std,
    f.is_resolved,
    f.is_default,
    f.principal_repaid,
    f.recoveries,
    f.net_principal_loss
FROM fact_loan f
JOIN dim_date d
    ON f.issue_date_key = d.date_key
JOIN dim_grade g
    ON f.grade_key = g.grade_key
JOIN dim_purpose p
    ON f.purpose_key = p.purpose_key
JOIN dim_income_band ib
    ON f.income_band_key = ib.income_band_key
WHERE f.is_resolved = 1
  AND f.is_default IN (0, 1);

-- -----------------------------------------------------------------------------
-- 2. Portfolio Executive Summary (Includes Unresolved Share Coverage KPI)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_kpi_portfolio_summary AS
SELECT
    COUNT(*)                                                        AS total_loans,
    SUM(CASE WHEN f.is_resolved = 1 THEN 1 ELSE 0 END)              AS resolved_loans,
    SUM(CASE WHEN f.is_resolved = 0 THEN 1 ELSE 0 END)              AS unresolved_loans,
    ROUND(
        SUM(CASE WHEN f.is_resolved = 0 THEN 1 ELSE 0 END)
        / NULLIF(COUNT(*), 0),
        6
    )                                                               AS unresolved_share,
    SUM(CASE WHEN f.is_resolved = 1 THEN f.funded_amount ELSE 0 END) AS resolved_funded_principal,
    ROUND(
        AVG(CASE WHEN f.is_resolved = 1 THEN f.funded_amount END),
        2
    )                                                               AS avg_resolved_loan_size,
    SUM(CASE WHEN f.is_resolved = 1 THEN f.is_default ELSE 0 END)   AS default_count,
    ROUND(
        SUM(CASE WHEN f.is_resolved = 1 THEN f.is_default ELSE 0 END)
        / NULLIF(SUM(CASE WHEN f.is_resolved = 1 THEN 1 ELSE 0 END), 0),
        6
    )                                                               AS default_rate_count,
    SUM(CASE WHEN f.is_resolved = 1 AND f.is_default = 1 THEN f.funded_amount ELSE 0 END) AS defaulted_principal,
    ROUND(
        SUM(CASE WHEN f.is_resolved = 1 AND f.is_default = 1 THEN f.funded_amount ELSE 0 END)
        / NULLIF(SUM(CASE WHEN f.is_resolved = 1 THEN f.funded_amount ELSE 0 END), 0),
        6
    )                                                               AS default_rate_dollar,
    ROUND(
        SUM(CASE WHEN f.is_resolved = 1 THEN f.funded_amount * f.int_rate ELSE 0 END)
        / NULLIF(SUM(CASE WHEN f.is_resolved = 1 THEN f.funded_amount ELSE 0 END), 0),
        6
    )                                                               AS weighted_avg_int_rate,
    SUM(CASE WHEN f.is_resolved = 1 THEN f.net_principal_loss ELSE 0 END) AS total_net_principal_loss,
    ROUND(
        SUM(CASE WHEN f.is_resolved = 1 THEN f.net_principal_loss ELSE 0 END)
        / NULLIF(SUM(CASE WHEN f.is_resolved = 1 THEN f.funded_amount ELSE 0 END), 0),
        6
    )                                                               AS net_loss_rate,
    ROUND(
        SUM(CASE WHEN f.is_resolved = 1 AND f.is_default = 1 THEN f.net_principal_loss ELSE 0 END)
        / NULLIF(SUM(CASE WHEN f.is_resolved = 1 AND f.is_default = 1 THEN f.funded_amount ELSE 0 END), 0),
        6
    )                                                               AS loss_severity,
    ROUND(
        SUM(CASE WHEN f.is_resolved = 1 AND f.is_default = 1 THEN NVL(f.recoveries, 0) ELSE 0 END)
        / NULLIF(SUM(CASE WHEN f.is_resolved = 1 AND f.is_default = 1 THEN f.funded_amount ELSE 0 END), 0),
        6
    )                                                               AS recovery_rate
FROM fact_loan f;

-- -----------------------------------------------------------------------------
-- 3. KPI View by Credit Grade & Sub-Grade (Resolved Loans)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_kpi_by_grade AS
SELECT
    grade,
    sub_grade,
    grade_sort_order,
    sub_grade_sort_order,
    COUNT(*)                                                        AS resolved_loans,
    SUM(is_default)                                                 AS default_count,
    ROUND(SUM(is_default) / NULLIF(COUNT(*), 0), 6)                 AS default_rate_count,
    SUM(funded_amount)                                              AS total_funded,
    SUM(CASE WHEN is_default = 1 THEN funded_amount ELSE 0 END)     AS defaulted_principal,
    ROUND(
        SUM(CASE WHEN is_default = 1 THEN funded_amount ELSE 0 END)
        / NULLIF(SUM(funded_amount), 0),
        6
    )                                                               AS default_rate_dollar,
    ROUND(
        SUM(funded_amount * int_rate) / NULLIF(SUM(funded_amount), 0),
        6
    )                                                               AS weighted_avg_int_rate,
    SUM(net_principal_loss)                                         AS total_net_principal_loss,
    ROUND(
        SUM(net_principal_loss) / NULLIF(SUM(funded_amount), 0),
        6
    )                                                               AS net_loss_rate,
    ROUND(
        SUM(CASE WHEN is_default = 1 THEN net_principal_loss ELSE 0 END)
        / NULLIF(SUM(CASE WHEN is_default = 1 THEN funded_amount ELSE 0 END), 0),
        6
    )                                                               AS loss_severity
FROM vw_loan_resolved
GROUP BY
    grade,
    sub_grade,
    grade_sort_order,
    sub_grade_sort_order;

-- -----------------------------------------------------------------------------
-- 4. KPI View by Loan Purpose (Resolved Loans)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_kpi_by_purpose AS
SELECT
    purpose_category,
    purpose_code,
    purpose_label,
    COUNT(*)                                                        AS resolved_loans,
    SUM(is_default)                                                 AS default_count,
    ROUND(SUM(is_default) / NULLIF(COUNT(*), 0), 6)                 AS default_rate_count,
    SUM(funded_amount)                                              AS total_funded,
    SUM(CASE WHEN is_default = 1 THEN funded_amount ELSE 0 END)     AS defaulted_principal,
    ROUND(
        SUM(CASE WHEN is_default = 1 THEN funded_amount ELSE 0 END)
        / NULLIF(SUM(funded_amount), 0),
        6
    )                                                               AS default_rate_dollar,
    ROUND(
        SUM(funded_amount * int_rate) / NULLIF(SUM(funded_amount), 0),
        6
    )                                                               AS weighted_avg_int_rate,
    SUM(net_principal_loss)                                         AS total_net_principal_loss,
    ROUND(
        SUM(net_principal_loss) / NULLIF(SUM(funded_amount), 0),
        6
    )                                                               AS net_loss_rate
FROM vw_loan_resolved
GROUP BY
    purpose_category,
    purpose_code,
    purpose_label;

-- -----------------------------------------------------------------------------
-- 5. KPI View by Origination Income Band (Resolved Loans)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_kpi_by_income_band AS
SELECT
    income_band_sort_order,
    income_band_code,
    income_band_label,
    COUNT(*)                                                        AS resolved_loans,
    SUM(is_default)                                                 AS default_count,
    ROUND(SUM(is_default) / NULLIF(COUNT(*), 0), 6)                 AS default_rate_count,
    SUM(funded_amount)                                              AS total_funded,
    ROUND(AVG(funded_amount), 2)                                    AS avg_funded_amount,
    ROUND(AVG(lti_ratio), 4)                                        AS avg_lti_ratio,
    ROUND(
        SUM(CASE WHEN is_default = 1 THEN funded_amount ELSE 0 END)
        / NULLIF(SUM(funded_amount), 0),
        6
    )                                                               AS default_rate_dollar,
    SUM(net_principal_loss)                                         AS total_net_principal_loss,
    ROUND(
        SUM(net_principal_loss) / NULLIF(SUM(funded_amount), 0),
        6
    )                                                               AS net_loss_rate
FROM vw_loan_resolved
GROUP BY
    income_band_sort_order,
    income_band_code,
    income_band_label;

-- -----------------------------------------------------------------------------
-- 6. KPI View by Origination Vintage (Tracks Both Coverage & Resolved Outcomes)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_kpi_by_vintage AS
SELECT
    d.date_key,
    d.year_num,
    d.year_quarter,
    d.year_month,
    d.vintage_label,
    COUNT(*)                                                        AS total_loans,
    SUM(CASE WHEN f.is_resolved = 1 THEN 1 ELSE 0 END)              AS resolved_loans,
    SUM(CASE WHEN f.is_resolved = 0 THEN 1 ELSE 0 END)              AS unresolved_loans,
    ROUND(
        SUM(CASE WHEN f.is_resolved = 0 THEN 1 ELSE 0 END)
        / NULLIF(COUNT(*), 0),
        6
    )                                                               AS unresolved_share,
    SUM(CASE WHEN f.is_resolved = 1 THEN f.funded_amount ELSE 0 END) AS resolved_funded_principal,
    SUM(CASE WHEN f.is_resolved = 1 THEN f.is_default ELSE 0 END)   AS default_count,
    ROUND(
        SUM(CASE WHEN f.is_resolved = 1 THEN f.is_default ELSE 0 END)
        / NULLIF(SUM(CASE WHEN f.is_resolved = 1 THEN 1 ELSE 0 END), 0),
        6
    )                                                               AS default_rate_count,
    ROUND(
        SUM(CASE WHEN f.is_resolved = 1 AND f.is_default = 1 THEN f.funded_amount ELSE 0 END)
        / NULLIF(SUM(CASE WHEN f.is_resolved = 1 THEN f.funded_amount ELSE 0 END), 0),
        6
    )                                                               AS default_rate_dollar,
    SUM(CASE WHEN f.is_resolved = 1 THEN f.net_principal_loss ELSE 0 END) AS total_net_principal_loss,
    ROUND(
        SUM(CASE WHEN f.is_resolved = 1 THEN f.net_principal_loss ELSE 0 END)
        / NULLIF(SUM(CASE WHEN f.is_resolved = 1 THEN f.funded_amount ELSE 0 END), 0),
        6
    )                                                               AS net_loss_rate
FROM fact_loan f
JOIN dim_date d
    ON f.issue_date_key = d.date_key
GROUP BY
    d.date_key,
    d.year_num,
    d.year_quarter,
    d.year_month,
    d.vintage_label;

-- -----------------------------------------------------------------------------
-- 7. KPI View by Origination Risk Band (Resolved Loans)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_kpi_by_risk_band AS
SELECT
    risk_band_sort_order,
    risk_band,
    COUNT(*)                                                        AS resolved_loans,
    ROUND(
        COUNT(*) / NULLIF(SUM(COUNT(*)) OVER (), 0),
        6
    )                                                               AS loan_share,
    SUM(funded_amount)                                              AS total_funded,
    ROUND(
        SUM(funded_amount) / NULLIF(SUM(SUM(funded_amount)) OVER (), 0),
        6
    )                                                               AS exposure_share,
    SUM(is_default)                                                 AS default_count,
    ROUND(SUM(is_default) / NULLIF(COUNT(*), 0), 6)                 AS default_rate_count,
    SUM(CASE WHEN is_default = 1 THEN funded_amount ELSE 0 END)     AS defaulted_principal,
    ROUND(
        SUM(CASE WHEN is_default = 1 THEN funded_amount ELSE 0 END)
        / NULLIF(SUM(funded_amount), 0),
        6
    )                                                               AS default_rate_dollar,
    ROUND(
        SUM(funded_amount * int_rate) / NULLIF(SUM(funded_amount), 0),
        6
    )                                                               AS weighted_avg_int_rate,
    SUM(net_principal_loss)                                         AS total_net_principal_loss,
    ROUND(
        SUM(net_principal_loss) / NULLIF(SUM(funded_amount), 0),
        6
    )                                                               AS net_loss_rate,
    ROUND(
        SUM(CASE WHEN is_default = 1 THEN net_principal_loss ELSE 0 END)
        / NULLIF(SUM(CASE WHEN is_default = 1 THEN funded_amount ELSE 0 END), 0),
        6
    )                                                               AS loss_severity
FROM vw_loan_resolved
GROUP BY
    risk_band_sort_order,
    risk_band;
