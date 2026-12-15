# Data Quality Report

- **Generated At:** `2026-12-15 04:07:08 UTC`
- **Source File:** `loan.csv.gz`
- **Clean Output:** `data/clean/loans_clean.csv` (`39,717` rows)
- **Quarantine Output:** `data/clean/loans_quarantine.csv` (`0` rows)

---

## 1. Rule-by-Rule Row Counts (Before & After)

| Step | Rule | Action | Rows Before | Rows After | Delta | Rows Affected / Flagged | Notes |
| :---: | :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| 1 | Load raw CSV | Ingest | 39,717 | 39,717 | +0 | 39,717 | Loaded `loan.csv.gz` with 111 source columns. |
| 2 | Drop non-data footer/blank rows | Filter | 39,717 | 39,717 | +0 | 0 | Removed trailing metadata/summary rows lacking loan_id and loan_status. |
| 3 | Deduplicate by loan_id | Filter | 39,717 | 39,717 | +0 | 0 | Dropped exact duplicate loan_id records (keep='first'). |
| 4 | Standardize types & parse origination fields | Transform | 39,717 | 39,717 | +0 | 0 | Parsed dates, terms, interest rates (decimal), employment length, and numeric fields; coalesced joint income/DTI where primary values were absent. |
| 5 | Normalize & validate loan_status codes | Quarantine | 39,717 | 39,717 | +0 | 0 | Normalized whitespace/casing/colon spacing, mapped policy-exception variants, and quarantined unrecognized or NULL loan_status rows. |
| 6 | Handle missing & extreme annual_income | Flag Only | 39,717 | 39,717 | +0 | 175 | Missing/<=0 income rows (0) routed to 'Missing / Invalid'; extreme income > $300,000.00 (175) flagged without deletion. |
| 7 | Flag extreme loan amounts & DTI outliers | Flag Only | 39,717 | 39,717 | +0 | 1,226 | Retained all rows; flagged invalid amounts (0), extreme amounts > $29,400.00 or funded>loan (1,226), and DTI outside [0, 100] (0). |
| 8 | Derive LTI, origination risk_band, and net_principal_loss | Enrich | 39,717 | 39,717 | +0 | 39,717 | Computed origination LTI, Low/Medium/High risk_band, and net_principal_loss on resolved loans. |

---

## 2. Outlier & Missingness Flags (Retained Rows)

| Flag Column | Flagged Rows | Share of Clean Rows |
| :--- | ---: | ---: |
| `flag_missing_income` | 0 | 0.00% |
| `flag_extreme_income` | 175 | 0.44% |
| `flag_invalid_loan_amount` | 0 | 0.00% |
| `flag_outlier_loan_amount` | 1,226 | 3.09% |
| `flag_outlier_dti` | 0 | 0.00% |
| `has_any_outlier_or_dq_flag` | 1,367 | 3.44% |

---

## 3. Standardized Loan Status Breakdown

| Standardized Status | Resolved? | Default? | Credit Policy Met? | Row Count |
| :--- | :---: | :---: | :---: | ---: |
| `Fully Paid` | 1 | 0 | 1 | 32,950 |
| `Charged Off` | 1 | 1 | 1 | 5,627 |
| `Current` | 0 | NULL | 1 | 1,140 |
