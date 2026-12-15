# 2-Minute Demo Video Script

**Target Duration:** `2:00` (~275 spoken words at ~135–145 words/min)  
**Pre-Recording Requirement:** Run `python python/clean.py`, load Oracle (`sql/01`–`05`), run `python python/reconcile_oracle.py`, and refresh Power BI Desktop so all `[bracketed]` metrics read directly from your live outputs.

---

### `0:00 – 0:20` | Problem & Leakage-Free Scope
- **On Screen:** Show `README.md` project structure and `docs/problem_and_kpis.md` (Section 2 & Section 4).
- **Narration:**
  > "This is the Loan Default Risk Dashboard—an end-to-end credit risk pipeline built with Python, Oracle SQL, and Power BI on LendingClub accepted loans. Our goal is to measure historical default and loss severity while classifying borrower risk using **only information known at loan issuance**—excluding post-origination payment fields to prevent data leakage, and excluding unresolved loans like `Current` or `Late` so active cohorts don't bias default rates."

---

### `0:20 – 0:45` | Data Cleaning, Outlier Flagging & Automated Tests
- **On Screen:** Show `python/clean.py`, `docs/data_quality_report.md`, and run `python -m unittest discover -s python/tests -v` in the terminal (`14 tests ... OK`).
- **Narration:**
  > "In `python/clean.py`, we standardize types, normalize inconsistent status strings including policy-exception loans, and quarantine unrecognized statuses. Crucially, missing incomes, extreme loan amounts, and DTI outliers are **flagged rather than silently deleted**, with exact before-and-after row counts logged to `docs/data_quality_report.md`. All cleaning rules, KPI formulas, and risk-band boundaries are verified by 14 automated unit tests."

---

### `0:45 – 1:10` | Oracle Star Schema & Python–Oracle Reconciliation
- **On Screen:** Show the Mermaid ER diagram in `docs/star_schema.md`, briefly scroll `sql/03_views.sql`, and open `docs/reconciliation_report.md`.
- **Narration:**
  > "Next, `sql/01_ddl.sql` and `02_load_star_schema.sql` load a star schema centered on `fact_loan` with dimensions for `date`, `grade`, `purpose`, and `income_band`. Analytical views power reporting KPIs, and `reconcile_oracle.py` cross-checks loan counts, default counts, and default rates across Python and Oracle by grade, income band, and purpose—pinpointing any rounding or staging mismatches."

---

### `1:10 – 1:45` | Power BI Dashboard & Three Interactive Drill-Downs
- **On Screen:** Open Power BI Desktop:
  1. Executive Overview KPI cards & Risk Band chart (`Low` → `Medium` → `High`).
  2. **Drill-Down 1:** Click a Grade bar (e.g., `D`) to drill into `Sub-Grade` (`D1`–`D5`).
  3. **Drill-Down 2:** Expand `Income Band` in the Segment matrix (or right-click → **Drill through → Loan Detail**).
  4. **Drill-Down 3:** Expand `Purpose` → `Loan` (or right-click a purpose bar → **Drill through → Loan Detail**).
- **Narration:**
  > "In Power BI, our Executive Overview shows `[Resolved Loans]` resolved loans, `[Total Funded]` in funded exposure, a `[Default Rate (Count)]` default rate, and `[Unresolved Share]` unresolved share for vintage context. Risk tiers separate cleanly from Low at `[Low Default Rate]` to High at `[High Default Rate]`. From there, analysts can drill directly from **Grade to Sub-Grade**, **Income Band to individual loans**, and **Purpose to individual loans**—or drill through to the Loan Detail page for underwriting-level inspection."

---

### `1:45 – 2:00` | Limitations & Wrap-Up
- **On Screen:** Return to `README.md` Limitations / Repository root.
- **Narration:**
  > "We also document key limitations transparently: recent vintages carry higher unresolved shares, accepted loans exclude rejected applicants, and baseline risk rules should be periodically recalibrated. Everything is reproducible and GitHub-ready—thanks for watching."
