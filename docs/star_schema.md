# Star Schema Design & ER Diagram

> [!NOTE]
> **Schema Binding Status:** `data/raw/` currently contains no dataset file yet. The star schema below implements the analytical model defined in [problem_and_kpis.md](../docs/problem_and_kpis.md) for Oracle Database (12c+). Exact staging column mappings from the raw CSV will be finalized once `data/raw/` is inspected.

---

## 1. Architecture Overview

The data warehouse layer uses a **star schema** centered on `fact_loan` with four conformed dimensions:
- **`dim_date`** — Origination issue month/date hierarchy (`YYYYMMDD` integer surrogate key, calendar year, quarter, month, vintage label).
- **`dim_grade`** — LendingClub credit grade and sub-grade hierarchy (`grade`, `sub_grade`, sort orders).
- **`dim_purpose`** — Normalized loan purpose and high-level purpose category.
- **`dim_income_band`** — Origination-time annual income brackets (`Under $40k` through `$150k+`, plus `Missing / Invalid`).

### Grain & Population Design
- **Fact Table Grain (`fact_loan`):** One row per accepted loan (`loan_id`).
- **Why `fact_loan` Holds Both Resolved and Unresolved Loans:**
  - `is_resolved` (`1` / `0`) and `is_default` (`1` / `0` / `NULL`) explicitly separate terminal outcomes from active/unresolved loans.
  - Analytical views (`vw_loan_resolved`, `vw_kpi_by_*`) filter `WHERE is_resolved = 1 AND is_default IN (0, 1)` so default-rate and loss KPIs strictly exclude unresolved loans.
  - Coverage views (`vw_kpi_portfolio_summary`, `vw_kpi_by_vintage`) read all rows of `fact_loan` to compute `Unresolved Share` alongside resolved-loan performance, preventing hidden vintage censoring.

---

## 2. Mermaid ER Diagram

```mermaid
erDiagram
    DIM_DATE {
        NUMBER date_key PK
        DATE full_date
        NUMBER year_num
        NUMBER quarter_num
        VARCHAR2 year_quarter
        NUMBER month_num
        VARCHAR2 month_name
        VARCHAR2 month_short
        VARCHAR2 year_month
        VARCHAR2 vintage_label
    }

    DIM_GRADE {
        NUMBER grade_key PK
        VARCHAR2 grade
        VARCHAR2 sub_grade
        NUMBER grade_sort_order
        NUMBER sub_grade_sort_order
    }

    DIM_PURPOSE {
        NUMBER purpose_key PK
        VARCHAR2 purpose_code
        VARCHAR2 purpose_label
        VARCHAR2 purpose_category
    }

    DIM_INCOME_BAND {
        NUMBER income_band_key PK
        VARCHAR2 income_band_code
        VARCHAR2 income_band_label
        NUMBER min_income_usd
        NUMBER max_income_usd
        NUMBER sort_order
    }

    FACT_LOAN {
        NUMBER loan_key PK
        VARCHAR2 loan_id
        NUMBER issue_date_key FK
        NUMBER grade_key FK
        NUMBER purpose_key FK
        NUMBER income_band_key FK
        NUMBER term_months
        VARCHAR2 home_ownership
        VARCHAR2 verification_status
        NUMBER emp_length_years
        VARCHAR2 addr_state
        VARCHAR2 application_type
        NUMBER credit_policy_met
        NUMBER loan_amount
        NUMBER funded_amount
        NUMBER int_rate
        NUMBER installment
        NUMBER annual_income
        NUMBER dti
        NUMBER lti_ratio
        NUMBER fico_orig_low
        NUMBER fico_orig_high
        NUMBER delinq_2yrs
        NUMBER pub_rec
        NUMBER inq_last_6mths
        VARCHAR2 risk_band
        VARCHAR2 loan_status_raw
        VARCHAR2 loan_status_std
        NUMBER is_resolved
        NUMBER is_default
        NUMBER principal_repaid
        NUMBER recoveries
        NUMBER net_principal_loss
        TIMESTAMP loaded_at_utc
    }

    DIM_DATE ||--o{ FACT_LOAN : "origination date"
    DIM_GRADE ||--o{ FACT_LOAN : "credit grade"
    DIM_PURPOSE ||--o{ FACT_LOAN : "loan purpose"
    DIM_INCOME_BAND ||--o{ FACT_LOAN : "income bracket"
```

---

## 3. Table Specifications

### 3.1 `dim_date`
| Column | Oracle Type | Nullable | Description |
| :--- | :--- | :---: | :--- |
| `date_key` | `NUMBER(8)` | No | Primary key in `YYYYMMDD` format (e.g., `20160101`), plus `-1` for unknown dates. |
| `full_date` | `DATE` | Yes | First day of origination month (`DATE` value; `NULL` for `-1` unknown row). |
| `year_num` | `NUMBER(4)` | Yes | 4-digit calendar year. |
| `quarter_num` | `NUMBER(1)` | Yes | Calendar quarter (`1`–`4`). |
| `year_quarter` | `VARCHAR2(10)` | No | Display label (`YYYY-QN` or `Unknown`). |
| `month_num` | `NUMBER(2)` | Yes | Calendar month (`1`–`12`). |
| `month_name` | `VARCHAR2(15)` | No | Full month name (e.g., `January`). |
| `month_short` | `VARCHAR2(10)` | No | 3-letter month abbreviation (e.g., `Jan`). |
| `year_month` | `VARCHAR2(10)` | No | Sortable month key (`YYYY-MM` or `Unknown`). |
| `vintage_label` | `VARCHAR2(15)` | No | Cohort label (`YYYY-MM` or `Unknown`). |

### 3.2 `dim_grade`
| Column | Oracle Type | Nullable | Description |
| :--- | :--- | :---: | :--- |
| `grade_key` | `NUMBER(10)` | No | Surrogate primary key (identity). |
| `grade` | `VARCHAR2(10)` | No | Credit grade (`A`–`G`, or `UNKNOWN`). |
| `sub_grade` | `VARCHAR2(10)` | No | Unique credit sub-grade (`A1`–`G5`, or `UNKNOWN`). |
| `grade_sort_order` | `NUMBER(3)` | No | Sort order (`1`–`7`, `99` for `UNKNOWN`). |
| `sub_grade_sort_order` | `NUMBER(3)` | No | Sort order (`11`–`75`, `999` for `UNKNOWN`). |

### 3.3 `dim_purpose`
| Column | Oracle Type | Nullable | Description |
| :--- | :--- | :---: | :--- |
| `purpose_key` | `NUMBER(10)` | No | Surrogate primary key (identity). |
| `purpose_code` | `VARCHAR2(64)` | No | Normalized lowercase key (unique, e.g., `debt_consolidation`, `unknown`). |
| `purpose_label` | `VARCHAR2(100)` | No | Human-readable label for dashboards. |
| `purpose_category` | `VARCHAR2(50)` | No | Grouped category (`Debt Refinancing`, `Personal & Major Purchase`, `Housing & Home`, `Business & Education`, `Other / Unknown`). |

### 3.4 `dim_income_band`
| Column | Oracle Type | Nullable | Description |
| :--- | :--- | :---: | :--- |
| `income_band_key` | `NUMBER(10)` | No | Surrogate primary key (identity). |
| `income_band_code` | `VARCHAR2(30)` | No | Unique bracket key (`UNDER_40K`, `40K_70K`, `70K_100K`, `100K_150K`, `150K_PLUS`, `MISSING_INVALID`). |
| `income_band_label` | `VARCHAR2(40)` | No | Display label (`Under $40k`, `$40k - <$70k`, `$70k - <$100k`, `$100k - <$150k`, `$150k+`, `Missing / Invalid`). |
| `min_income_usd` | `NUMBER(14,2)` | Yes | Inclusive lower bound in USD (`NULL` for `Missing / Invalid`). |
| `max_income_usd` | `NUMBER(14,2)` | Yes | Exclusive upper bound in USD (`NULL` for open-ended `$150k+` and `Missing / Invalid`). |
| `sort_order` | `NUMBER(2)` | No | Deterministic display sort order (`1`–`6`). |

### 3.5 `fact_loan`
- **Keys & Degenerate Dimensions:** `loan_key` (PK), `loan_id` (unique business key), `issue_date_key`, `grade_key`, `purpose_key`, `income_band_key`, `term_months`, `home_ownership`, `verification_status`, `emp_length_years`, `addr_state`, `application_type`, `credit_policy_met`.
- **Origination Measures & Risk Inputs:** `loan_amount`, `funded_amount`, `int_rate` (decimal fraction, e.g. `0.125000` for 12.5%), `installment`, `annual_income`, `dti` (percentage points, e.g. `18.50`), `lti_ratio`, `fico_orig_low`, `fico_orig_high`, `delinq_2yrs`, `pub_rec`, `inq_last_6mths`, `risk_band` (`Low`, `Medium`, `High`).
- **Outcome & Retrospective Measures:** `loan_status_raw`, `loan_status_std`, `is_resolved` (`1`/`0`), `is_default` (`1`/`0`/`NULL`), `principal_repaid`, `recoveries`, `net_principal_loss`.

---

## 4. Oracle SQL Script Execution Order

1. [01_ddl.sql](../sql/01_ddl.sql) — Creates staging (`stg_loan_clean`), quarantine (`stg_loan_quarantine`), dimensions (`dim_date`, `dim_grade`, `dim_purpose`, `dim_income_band`), `fact_loan`, constraints, and indexes.
2. [02_load_star_schema.sql](../sql/02_load_star_schema.sql) — Seeds conformed dimensions, quarantines unrecognized loan statuses, and merges staging rows into `fact_loan`.
3. [03_views.sql](../sql/03_views.sql) — Creates Power BI and analytical KPI views (`vw_loan_resolved` and `vw_kpi_*`).
4. [04_risk_band_queries.sql](../sql/04_risk_band_queries.sql) — Provides origination risk-band validation, rule-trigger diagnostics, and cross-tab analytical queries.
