-- =============================================================================
-- 05_reconciliation_checks.sql
-- Oracle Database (12c+) Queries for Python <-> Oracle Reconciliation
-- Outputs canonical loan_count, default_count, and default_rate by:
--   1) Portfolio Summary
--   2) Grade (rolled up from sub_grade to grade)
--   3) Income Band
--   4) Purpose
-- Plus diagnostic queries to isolate mismatch causes.
-- =============================================================================

-- -----------------------------------------------------------------------------
-- Check 1: Overall Portfolio Counts & Default Rate (Compare to Python Totals)
-- Export result as: ora_summary.csv (if reconciling via CSV exports)
-- -----------------------------------------------------------------------------
SELECT
    COUNT(*)                                                        AS total_fact_rows,
    SUM(CASE WHEN is_resolved = 1 THEN 1 ELSE 0 END)              AS resolved_loan_count,
    SUM(CASE WHEN is_resolved = 0 THEN 1 ELSE 0 END)              AS unresolved_loan_count,
    SUM(CASE WHEN is_resolved = 1 THEN is_default ELSE 0 END)       AS default_count,
    ROUND(
        SUM(CASE WHEN is_resolved = 1 THEN is_default ELSE 0 END)
        / NULLIF(SUM(CASE WHEN is_resolved = 1 THEN 1 ELSE 0 END), 0),
        8
    )                                                               AS default_rate_exact,
    ROUND(
        SUM(CASE WHEN is_resolved = 1 THEN is_default ELSE 0 END)
        / NULLIF(SUM(CASE WHEN is_resolved = 1 THEN 1 ELSE 0 END), 0),
        6
    )                                                               AS default_rate_view_6dp
FROM fact_loan;

-- -----------------------------------------------------------------------------
-- Check 2: Resolved Loan Counts, Default Counts & Default Rates by Grade
-- Export result as: ora_by_grade.csv
-- Note: Rolls up sub_grade rows in vw_kpi_by_grade by summing counts (never
-- averaging sub-grade rates).
-- -----------------------------------------------------------------------------
SELECT
    grade,
    MIN(grade_sort_order)                                           AS grade_sort_order,
    SUM(resolved_loans)                                             AS loan_count,
    SUM(default_count)                                              AS default_count,
    ROUND(SUM(default_count) / NULLIF(SUM(resolved_loans), 0), 8)   AS default_rate,
    ROUND(SUM(default_count) / NULLIF(SUM(resolved_loans), 0), 6)   AS default_rate_6dp
FROM vw_kpi_by_grade
GROUP BY grade
ORDER BY MIN(grade_sort_order), grade;

-- -----------------------------------------------------------------------------
-- Check 3: Resolved Loan Counts, Default Counts & Default Rates by Income Band
-- Export result as: ora_by_income_band.csv
-- -----------------------------------------------------------------------------
SELECT
    income_band_code,
    income_band_label,
    income_band_sort_order,
    resolved_loans                                                  AS loan_count,
    default_count,
    ROUND(default_count / NULLIF(resolved_loans, 0), 8)             AS default_rate,
    default_rate_count                                              AS default_rate_6dp
FROM vw_kpi_by_income_band
ORDER BY income_band_sort_order;

-- -----------------------------------------------------------------------------
-- Check 4: Resolved Loan Counts, Default Counts & Default Rates by Purpose
-- Export result as: ora_by_purpose.csv
-- -----------------------------------------------------------------------------
SELECT
    purpose_code,
    purpose_label,
    purpose_category,
    resolved_loans                                                  AS loan_count,
    default_count,
    ROUND(default_count / NULLIF(resolved_loans, 0), 8)             AS default_rate,
    default_rate_count                                              AS default_rate_6dp
FROM vw_kpi_by_purpose
ORDER BY resolved_loans DESC, purpose_code;

-- -----------------------------------------------------------------------------
-- Diagnostic A: Staging vs. Fact vs. Quarantine Balance Check
-- Explains count drops between stg_loan_clean and fact_loan.
-- -----------------------------------------------------------------------------
SELECT 'stg_loan_clean (raw staged rows)' AS stage_name, COUNT(*) AS row_count FROM stg_loan_clean
UNION ALL
SELECT 'stg_loan_clean (distinct loan_id)', COUNT(DISTINCT loan_id) FROM stg_loan_clean
UNION ALL
SELECT 'fact_loan (all loaded rows)', COUNT(*) FROM fact_loan
UNION ALL
SELECT 'fact_loan (resolved only)', COUNT(*) FROM fact_loan WHERE is_resolved = 1
UNION ALL
SELECT 'fact_loan (unresolved excluded from default KPIs)', COUNT(*) FROM fact_loan WHERE is_resolved = 0
UNION ALL
SELECT 'stg_loan_quarantine (unrecognized/NULL statuses)', COUNT(*) FROM stg_loan_quarantine;

-- -----------------------------------------------------------------------------
-- Diagnostic B: Duplicate loan_id & Quarantined Status Breakdown
-- -----------------------------------------------------------------------------
SELECT
    loan_id,
    COUNT(*) AS duplicate_rows
FROM stg_loan_clean
GROUP BY loan_id
HAVING COUNT(*) > 1
ORDER BY COUNT(*) DESC;

SELECT
    NVL(loan_status_raw, '<NULL>') AS loan_status_raw,
    quarantine_reason,
    COUNT(*) AS quarantined_rows
FROM stg_loan_quarantine
GROUP BY NVL(loan_status_raw, '<NULL>'), quarantine_reason
ORDER BY COUNT(*) DESC;

-- -----------------------------------------------------------------------------
-- Diagnostic C: Policy-Exception Loans & Unknown Dimension Keys in fact_loan
-- -----------------------------------------------------------------------------
SELECT
    SUM(CASE WHEN credit_policy_met = 0 THEN 1 ELSE 0 END) AS policy_exception_rows,
    SUM(CASE WHEN g.grade = 'UNKNOWN' THEN 1 ELSE 0 END)   AS unknown_grade_rows,
    SUM(CASE WHEN p.purpose_code = 'unknown' THEN 1 ELSE 0 END) AS unknown_purpose_rows,
    SUM(CASE WHEN ib.income_band_code = 'MISSING_INVALID' THEN 1 ELSE 0 END) AS missing_income_rows,
    SUM(CASE WHEN f.issue_date_key = -1 THEN 1 ELSE 0 END) AS unknown_date_rows
FROM fact_loan f
JOIN dim_grade g ON f.grade_key = g.grade_key
JOIN dim_purpose p ON f.purpose_key = p.purpose_key
JOIN dim_income_band ib ON f.income_band_key = ib.income_band_key;
