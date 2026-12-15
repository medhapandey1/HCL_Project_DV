# Power BI Desktop Build Guide

> [!NOTE]
> **Schema & Data Status:** This guide maps directly to the Oracle star schema in [star_schema.md](../docs/star_schema.md) ([01_ddl.sql](../sql/01_ddl.sql), [03_views.sql](../sql/03_views.sql)) and the KPI definitions in [problem_and_kpis.md](../docs/problem_and_kpis.md). Populate Oracle (`fact_loan` + dimensions) or generate `data/clean/loans_clean.csv` via [clean.py](../python/clean.py) before refreshing the `.pbix` file.

---

## 1. Step-by-Step Power BI Desktop Setup

### Step 1: Connect to the Data Source
**Option A — Recommended (Oracle Star Schema):**
1. Open **Power BI Desktop** → **Home** → **Get data** → **Oracle database**.
2. Enter your Oracle **Server** (`host:port/service_name`) and choose **Import** mode (recommended for fast DAX responsiveness across large loan tables; use **DirectQuery** only if policy requires live queries).
3. In the **Navigator**, select the five star-schema tables (not the pre-aggregated `vw_kpi_*` views, so all slicers and drill-downs work dynamically):
   - `FACT_LOAN` (rename to `fact_loan`)
   - `DIM_DATE` (rename to `dim_date`)
   - `DIM_GRADE` (rename to `dim_grade`)
   - `DIM_PURPOSE` (rename to `dim_purpose`)
   - `DIM_INCOME_BAND` (rename to `dim_income_band`)
4. Click **Transform Data** to verify column types in Power Query.

**Option B — Fallback (Local Clean CSV):**
1. If connecting directly to `data/clean/loans_clean.csv` without Oracle, use **Get data** → **Text/CSV** to load `loans_clean.csv` as `fact_loan`, duplicate/reference it in Power Query to build distinct dimension tables (`dim_grade`, `dim_purpose`, `dim_income_band`, `dim_date`) with matching sort columns and keys, and load the resulting star schema.

---

### Step 2: Power Query Type Verification & Cleanup
In **Power Query Editor**, verify these data types before clicking **Close & Apply**:
- `dim_date`: `date_key` (`Whole Number`), `full_date` (`Date`), `year_num` (`Whole Number`), `quarter_num` (`Whole Number`), `month_num` (`Whole Number`), `year_quarter` / `year_month` / `vintage_label` (`Text`).
- `dim_grade`: `grade_key`, `grade_sort_order`, `sub_grade_sort_order` (`Whole Number`); `grade`, `sub_grade` (`Text`).
- `dim_purpose`: `purpose_key` (`Whole Number`); `purpose_code`, `purpose_label`, `purpose_category` (`Text`).
- `dim_income_band`: `income_band_key`, `sort_order` (`Whole Number`); `min_income_usd`, `max_income_usd` (`Decimal Number`); `income_band_code`, `income_band_label` (`Text`).
- `fact_loan`:
  - Keys & integer flags: `loan_key`, `issue_date_key`, `grade_key`, `purpose_key`, `income_band_key`, `term_months`, `credit_policy_met`, `fico_orig_low`, `fico_orig_high`, `delinq_2yrs`, `pub_rec`, `inq_last_6mths`, `is_resolved`, `is_default` → **Whole Number**
  - Currency & ratios: `loan_amount`, `funded_amount`, `installment`, `annual_income`, `principal_repaid`, `recoveries`, `net_principal_loss` → **Fixed Decimal Number** (or **Decimal Number**); `int_rate`, `dti`, `lti_ratio`, `emp_length_years` → **Decimal Number**.

---

### Step 3: Build Star Schema Relationships (Model View)
Switch to **Model view** and verify (or create) four **1-to-many (`1:*`)**, **Single** cross-filter direction relationships:
1. `dim_date[date_key]` (`1`) → `fact_loan[issue_date_key]` (`*`)
2. `dim_grade[grade_key]` (`1`) → `fact_loan[grade_key]` (`*`)
3. `dim_purpose[purpose_key]` (`1`) → `fact_loan[purpose_key]` (`*`)
4. `dim_income_band[income_band_key]` (`1`) → `fact_loan[income_band_key]` (`*`)

Hide surrogate key columns (`loan_key`, `issue_date_key`, `grade_key`, `purpose_key`, `income_band_key`, `dim_date[date_key]`, `dim_grade[grade_key]`, `dim_purpose[purpose_key]`, `dim_income_band[income_band_key]`) in Report view so report authors only use descriptive dimension columns and explicit DAX measures.

---

### Step 4: Configure Sort-By Columns & Calculated Sort Helper
In **Table view** (or **Model view** → Properties):
1. Add a calculated column on `fact_loan` so `risk_band` always sorts `Low` → `Medium` → `High`:
   ```dax
   risk_band_sort_order =
   SWITCH(
       fact_loan[risk_band],
       "Low", 1,
       "Medium", 2,
       "High", 3,
       99
   )
   ```
2. Apply **Column tools → Sort by column**:
   - `fact_loan[risk_band]` → Sort by `fact_loan[risk_band_sort_order]`
   - `dim_grade[grade]` → Sort by `dim_grade[grade_sort_order]`
   - `dim_grade[sub_grade]` → Sort by `dim_grade[sub_grade_sort_order]`
   - `dim_income_band[income_band_label]` → Sort by `dim_income_band[sort_order]`
   - `dim_date[year_month]` → Sort by `dim_date[date_key]`
   - `dim_date[vintage_label]` → Sort by `dim_date[date_key]`
   - `dim_date[month_name]` and `dim_date[month_short]` → Sort by `dim_date[month_num]`
3. Create a **Grade Hierarchy** inside `dim_grade`: right-click `dim_grade[grade]` → **Create hierarchy** → add `dim_grade[sub_grade]` below `grade` (name it `Grade Hierarchy`).

---

## 2. DAX Measures

Create a dedicated measure table: **Home → Enter data** → create an empty table named `_Measures`, load it, add the measures below, and hide `Column1` so `_Measures` displays as a clean measure folder.

### 2.1 Volume & Data Coverage Measures
```dax
Total Loans (All) =
COUNTROWS(fact_loan)
```

```dax
Resolved Loans =
CALCULATE(
    COUNTROWS(fact_loan),
    fact_loan[is_resolved] = 1,
    fact_loan[is_default] IN { 0, 1 }
)
```

```dax
Unresolved Loans =
CALCULATE(
    COUNTROWS(fact_loan),
    fact_loan[is_resolved] = 0
)
```

```dax
Unresolved Share =
DIVIDE([Unresolved Loans], [Total Loans (All)])
```
*Format: Percentage (`0.0%`).*

```dax
Total Funded (Resolved) =
CALCULATE(
    SUM(fact_loan[funded_amount]),
    fact_loan[is_resolved] = 1,
    fact_loan[is_default] IN { 0, 1 }
)
```
*Format: Currency (`$#,##0`).*

```dax
Avg Loan Size (Resolved) =
DIVIDE([Total Funded (Resolved)], [Resolved Loans])
```
*Format: Currency (`$#,##0`).*

### 2.2 Default & Credit Risk Measures
```dax
Default Count =
CALCULATE(
    COUNTROWS(fact_loan),
    fact_loan[is_resolved] = 1,
    fact_loan[is_default] = 1
)
```

```dax
Default Rate (Count) =
DIVIDE([Default Count], [Resolved Loans])
```
*Format: Percentage (`0.00%`).*

```dax
Defaulted Principal =
CALCULATE(
    SUM(fact_loan[funded_amount]),
    fact_loan[is_resolved] = 1,
    fact_loan[is_default] = 1
)
```
*Format: Currency (`$#,##0`).*

```dax
Default Rate (Dollar) =
DIVIDE([Defaulted Principal], [Total Funded (Resolved)])
```
*Format: Percentage (`0.00%`).*

```dax
Weighted Avg Interest Rate =
DIVIDE(
    CALCULATE(
        SUMX(
            fact_loan,
            fact_loan[funded_amount] * fact_loan[int_rate]
        ),
        fact_loan[is_resolved] = 1,
        fact_loan[is_default] IN { 0, 1 }
    ),
    [Total Funded (Resolved)]
)
```
*Format: Percentage (`0.00%`).*

```dax
Avg DTI (Resolved) =
CALCULATE(
    AVERAGE(fact_loan[dti]),
    fact_loan[is_resolved] = 1,
    fact_loan[is_default] IN { 0, 1 }
)
```
*Format: Decimal (`0.00`, representing percentage points).*

```dax
Avg LTI Ratio (Resolved) =
CALCULATE(
    AVERAGE(fact_loan[lti_ratio]),
    fact_loan[is_resolved] = 1,
    fact_loan[is_default] IN { 0, 1 }
)
```
*Format: Decimal (`0.00`).*

```dax
Resolved Loan Share =
DIVIDE(
    [Resolved Loans],
    CALCULATE([Resolved Loans], ALLSELECTED(fact_loan))
)
```
*Format: Percentage (`0.0%`).*

### 2.3 Retrospective Loss & Recovery Measures
```dax
Total Net Principal Loss =
CALCULATE(
    SUM(fact_loan[net_principal_loss]),
    fact_loan[is_resolved] = 1,
    fact_loan[is_default] IN { 0, 1 }
)
```
*Format: Currency (`$#,##0`).*

```dax
Net Loss Rate =
DIVIDE([Total Net Principal Loss], [Total Funded (Resolved)])
```
*Format: Percentage (`0.00%`).*

```dax
Total Recoveries (Defaulted) =
CALCULATE(
    SUM(fact_loan[recoveries]),
    fact_loan[is_resolved] = 1,
    fact_loan[is_default] = 1
)
```
*Format: Currency (`$#,##0`).*

```dax
Loss Severity (LGD Proxy) =
DIVIDE(
    CALCULATE([Total Net Principal Loss], fact_loan[is_default] = 1),
    [Defaulted Principal]
)
```
*Format: Percentage (`0.00%`).*

```dax
Recovery Rate =
DIVIDE([Total Recoveries (Defaulted)], [Defaulted Principal])
```
*Format: Percentage (`0.00%`).*

### 2.4 Conditional Formatting Helper Measure
```dax
Risk Band Color =
SWITCH(
    SELECTEDVALUE(fact_loan[risk_band]),
    "Low",    "#1B7F5C",
    "Medium", "#D9822B",
    "High",   "#C0392B",
    "#6C757D"
)
```

---

## 3. Slicers & Filter Pane Configuration

Place a consistent **left or top slicer bar** on the main analytical pages and sync slicers across pages via **View → Sync slicers**:

| Slicer Name | Source Field | Visual Style | Notes |
| :--- | :--- | :--- | :--- |
| **Origination Year** | `dim_date[year_num]` | Dropdown / Tile | Filters vintage cohorts; keep `-1` (`Unknown`) visible only if present. |
| **Risk Band** | `fact_loan[risk_band]` | Horizontal Tiles | Displays `Low`, `Medium`, `High` in risk order. |
| **Credit Grade** | `dim_grade[grade]` | Dropdown (Multi-select) | Allows quick isolation of prime vs. sub-prime grades. |
| **Loan Term** | `fact_loan[term_months]` | Horizontal Tiles | `36` vs. `60` months. |
| **Income Band** | `dim_income_band[income_band_label]` | Dropdown | Sorted `Under $40k` → `$150k+` → `Missing / Invalid`. |
| **Purpose Category** | `dim_purpose[purpose_category]` | Dropdown | High-level purpose grouping. |
| **Credit Policy Met** | `fact_loan[credit_policy_met]` | Dropdown | `1` (Standard Policy) vs. `0` (Policy Exception). |
| **Verification Status** | `fact_loan[verification_status]` | Filter Pane (All Pages) | Keeps page layout clean while enabling verification slicing. |
| **Borrower State** | `fact_loan[addr_state]` | Filter Pane (All Pages) | Enables regional filtering. |

---

## 4. Report Pages & Required Drill-Downs

### Recommended Page Layout
1. **Page 1 — Executive Portfolio Overview**
   - Top KPI Cards: `[Resolved Loans]`, `[Total Funded (Resolved)]`, `[Default Rate (Count)]`, `[Default Rate (Dollar)]`, `[Net Loss Rate]`, `[Unresolved Share]`.
   - Clustered Column + Line Combo by `fact_loan[risk_band]` (`[Resolved Loans]` vs. `[Default Rate (Count)]`).
   - Line & Stacked Column Chart by `dim_date[year_quarter]` (`[Total Loans (All)]` / `[Default Rate (Count)]` / `[Unresolved Share]`).
2. **Page 2 — Underwriting & Risk Drivers**
   - Matrix: `dim_income_band[income_band_label]` (rows) × `fact_loan[risk_band]` (columns) showing `[Default Rate (Count)]` and `[Total Funded (Resolved)]`.
   - Clustered Bar: `dim_grade[grade]` split by `fact_loan[term_months]` showing `[Default Rate (Count)]`.
3. **Page 3 — Segment Drill-Downs** (hosts the in-visual drill-down matrices/charts described below).
4. **Page 4 — Loan Detail (Drillthrough Target Page)**
   - Dedicated **Table** visual listing individual loans: `fact_loan[loan_id]`, `dim_date[year_month]`, `dim_grade[sub_grade]`, `fact_loan[risk_band]`, `dim_income_band[income_band_label]`, `dim_purpose[purpose_label]`, `fact_loan[term_months]`, `fact_loan[funded_amount]`, `fact_loan[int_rate]`, `fact_loan[annual_income]`, `fact_loan[dti]`, `fact_loan[lti_ratio]`, `fact_loan[fico_orig_low]`, `fact_loan[loan_status_std]`, `fact_loan[net_principal_loss]`.
   - Apply a visual-level filter (`[Resolved Loans] = 1` or `fact_loan[is_resolved] = 1`) if showing resolved loans only, and add a **Back** button (**Insert → Buttons → Back**).

---

### Drill-Down 1: Grade → Sub-Grade (In-Visual Hierarchy Drill)
1. On **Page 1** or **Page 3**, add a **Line and clustered column chart** (and/or a **Matrix** visual).
2. Drag `dim_grade[Grade Hierarchy]` (`grade` → `sub_grade`) into **X-axis** (or **Rows** on the Matrix).
3. Add `[Resolved Loans]` to **Column y-axis** and `[Default Rate (Count)]`, `[Weighted Avg Interest Rate]` to **Line y-axis** (on Matrix, add `[Resolved Loans]`, `[Default Count]`, `[Default Rate (Count)]`, `[Default Rate (Dollar)]`, `[Net Loss Rate]`).
4. Turn on **Drill mode** (the single downward arrow icon in the visual header):
   - Clicking a grade bar (e.g., `D`) drills down to its five sub-grades (`D1`–`D5`).
   - Clicking the **Expand all down one level** icon (forked arrow) shows all `A1`–`G5` sub-grades sorted via `sub_grade_sort_order`.

---

### Drill-Down 2: Income Band → Loan (In-Visual Matrix + Cross-Page Drillthrough)
Support both quick inline expansion and full-page loan inspection:

**A. In-Visual Matrix Drill-Down (`Income Band → Loan`):**
1. Add a **Matrix** visual on **Page 3**.
2. Drag `dim_income_band[income_band_label]` and then `fact_loan[loan_id]` into **Rows**.
3. Drag `[Resolved Loans]`, `[Default Count]`, `[Default Rate (Count)]`, `[Total Funded (Resolved)]`, `[Avg LTI Ratio (Resolved)]`, `[Total Net Principal Loss]` into **Values**.
4. Right-click `dim_income_band[income_band_label]` in the Matrix header → **Sort by** `income_band_label` ascending (uses `sort_order`).
5. Click **Drill down** on any income bracket (e.g., `Under $40k`) to inspect individual `loan_id` rows inside that bracket.
   - *Performance tip:* On multi-hundred-thousand-row LendingClub files, keep a **Top N** visual filter on `fact_loan[loan_id]` (e.g., Top 500 by `funded_amount` or `net_principal_loss`) on the inline matrix, and use **B** below for full filtered inspection.

**B. Cross-Page Drillthrough (`Income Band → Loan Detail Page`):**
1. Open **Page 4 (`Loan Detail`)**.
2. In the **Visualizations** pane under **Drill through**, drag `dim_income_band[income_band_label]` into the **Add drill-through fields here** well (keep **Cross-report** off, **Keep all filters** on).
3. Right-click any income bracket bar/row on **Page 1**, **Page 2**, or **Page 3** → **Drill through → Loan Detail** to inspect the filtered loans for that income band.

---

### Drill-Down 3: Purpose → Loan (In-Visual Matrix + Cross-Page Drillthrough)
**A. In-Visual Matrix Drill-Down (`Purpose Category → Purpose → Loan`):**
1. Add a **Matrix** visual on **Page 3**.
2. Drag `dim_purpose[purpose_category]`, `dim_purpose[purpose_label]`, and `fact_loan[loan_id]` (in that order) into **Rows** (or use `purpose_label` → `loan_id` for a direct 2-level drill).
3. Drag `[Resolved Loans]`, `[Total Funded (Resolved)]`, `[Default Count]`, `[Default Rate (Count)]`, `[Default Rate (Dollar)]`, `[Net Loss Rate]` into **Values**.
4. Use the **Drill down** icon to step from `purpose_category` → `purpose_label` → `loan_id` (and apply a Top-N filter on `loan_id` if rendering large datasets).

**B. Cross-Page Drillthrough (`Purpose → Loan Detail Page`):**
1. On **Page 4 (`Loan Detail`)**, also drag `dim_purpose[purpose_label]` and `dim_purpose[purpose_category]` into the **Drill through** well alongside `dim_income_band[income_band_label]` (Power BI automatically offers drillthrough whenever the source visual uses any of the fields in the well, or create two dedicated drillthrough targets if you prefer separate layouts).
2. Right-click any purpose bar or matrix row (e.g., `Debt Consolidation` or `Small Business`) → **Drill through → Loan Detail** to view the underlying loans.

---

## 5. Pre-Publish Validation Checklist

Before saving and sharing the `.pbix` file in `powerbi/`:
1. **Reconcile KPIs Against Oracle & Python:** Verify `[Total Loans (All)]`, `[Resolved Loans]`, `[Default Count]`, and `[Default Rate (Count)]` on an unfiltered page match `Check 1–4` in [05_reconciliation_checks.sql](../sql/05_reconciliation_checks.sql) and [reconciliation_report.md](../docs/reconciliation_report.md).
2. **Test All 3 Drill-Downs:** Verify `Grade → Sub-Grade`, `Income Band → Loan`, and `Purpose → Loan` both in-visual and via **Drill through → Loan Detail** (plus the **Back** button).
3. **Verify Sort Orders:** Confirm `risk_band` renders `Low`, `Medium`, `High` and `income_band_label` renders `Under $40k` through `$150k+`, `Missing / Invalid`.
4. **Verify Unresolved Loan Exclusion:** Confirm `Current` / `Late` / `Issued` loans appear in `[Total Loans (All)]` and `[Unresolved Share]`, and are excluded from `[Resolved Loans]` and all default-rate/loss KPIs.
