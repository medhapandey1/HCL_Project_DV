# Problem Statement, KPI Formulas & Risk Bands

> [!NOTE]
> **Dataset Inspection Pending:** `data/raw/` does not yet contain the LendingClub accepted loans file. All exact column names, observed status strings, and threshold calibrations in this specification are **baseline definitions** to be verified against the actual file columns once placed in `data/raw/`. No sample data, counts, or empirical results are assumed or reported here.

---

## 1. Problem Statement

Consumer lending portfolios require disciplined underwriting and ongoing risk monitoring to balance loan growth against credit losses. Historical LendingClub accepted loan records capture borrower credit profiles at origination alongside eventual repayment outcomes.

### Business Objective
Build an analytical pipeline and Power BI risk dashboard to:
1. Measure historical **default incidence** and **dollar loss severity** across completed loans.
2. Identify key **origination-time risk drivers** (credit grade, borrower income, debt-to-income ratio, loan term, credit bureau history, purpose, and geography).
3. Segment borrowers into transparent **income bands** and **Low / Medium / High origination risk tiers** using **only information known when the loan was issued**, preventing post-origination data leakage.
4. Track portfolio performance and cohort (vintage) trends while explicitly accounting for unresolved/censored loans.

### Analytical Scope & Unit of Analysis
- **Grain:** One row per accepted loan record (unique loan identifier, to be verified upon raw data inspection).
- **Modeling & Default-Rate Population:** Completed/resolved loans only (`Fully Paid`, `Charged Off`, `Default`, and mapped policy-exception equivalents).
- **Operational Context Population:** Unresolved loans are excluded from default-rate calculations and risk calibration, but tracked separately via an **Unresolved Share** data-coverage metric so vintage maturity is transparent.

---

## 2. Target Definition & Loan Status Mapping

### 2.1 Binary Target (`is_default`)
| Outcome Class | Target Value (`is_default`) | Included in Default KPIs? | Definition |
| :--- | :---: | :---: | :--- |
| **Default** | `1` | Yes | Loan reached terminal charge-off or default (`Charged Off`, `Default`). |
| **Non-Default** | `0` | Yes | Loan was paid off in full (`Fully Paid`). |
| **Unresolved** | `NULL` (Excluded) | No | Loan has not reached a final repayment outcome. |

### 2.2 Why Unresolved Loans Are Excluded
Unresolved loans (such as `Current`, `In Grace Period`, `Late (16-30 days)`, `Late (31-120 days)`, and `Issued`) must be excluded from `is_default` calculations for three reasons:
1. **Right-Censoring Bias:** A loan marked `Current` has not finished its term and can still default before maturity. Treating `Current` as `Non-Default (0)` systematically understates true default rates.
2. **Vintage Distortion:** Newer origination vintages have a much higher proportion of `Current` loans and very little time on book. Including them creates an illusion that recent vintages perform far better than older, fully matured vintages.
3. **Label Ambiguity in Delinquency States:** Loans in `In Grace Period` or `Late (...)` are distressed, not yet terminally resolved—some will cure to `Fully Paid`, while others will roll to `Charged Off`. Mixing interim delinquency with terminal outcomes breaks target consistency.

### 2.3 Variant Status Label Mapping
During ingestion, loan status strings must be normalized (trim leading/trailing whitespace, collapse repeated internal spaces, and compare case-insensitively) before mapping:

| Raw / Variant Status Label (Normalized Match) | Target (`is_default`) | Inclusion | Policy Flag (`credit_policy_met`) | Notes |
| :--- | :---: | :---: | :---: | :--- |
| `Fully Paid` | `0` | Include | `True` | Standard non-default completion. |
| `Charged Off` | `1` | Include | `True` | Standard default outcome. |
| `Default` | `1` | Include | `True` | Terminal default outcome. |
| `Does not meet the credit policy. Status:Fully Paid` | `0` | Include (Flagged) | `False` | Historical policy-exception loan that paid in full; keep `credit_policy_met` flag so analysts can toggle standard-policy vs. all-history views. |
| `Does not meet the credit policy. Status:Charged Off` | `1` | Include (Flagged) | `False` | Historical policy-exception loan that charged off; tracked with `credit_policy_met = False`. |
| `Current` | `NULL` | Exclude | `True` | Active, right-censored loan. |
| `In Grace Period` | `NULL` | Exclude | `True` | Active loan within grace window; outcome unresolved. |
| `Late (16-30 days)` | `NULL` | Exclude | `True` | Early delinquency; outcome unresolved. |
| `Late (31-120 days)` | `NULL` | Exclude | `True` | Late delinquency; outcome unresolved. |
| `Issued` | `NULL` | Exclude | `True` | Newly issued; outcome unresolved. |
| Any `NULL`, blank, or unrecognized status | Quarantine | Exclude | `NULL` | Must raise a pipeline validation error/quarantine log rather than being silently coerced. |

> [!IMPORTANT]
> **Pending Verification:** Exact status strings, punctuation/spacing variations (for example, around `Status:`), and counts of policy-exception rows will be verified directly against the raw dataset once placed in `data/raw/`.

---

## 3. KPI Formulas

All default-rate and loss KPIs below operate on the **resolved population** ($\text{is\_default} \in \{0, 1\}$) unless explicitly marked as a data-coverage KPI on all records. Exact dataset column names will be bound after inspecting `data/raw/`.

### 3.1 Volume & Coverage KPIs
- **Total Loans (All Records):**
  $$N_{\text{total}} = \text{COUNT}(\text{loan\_id})$$
- **Resolved Loan Count:**
  $$N_{\text{resolved}} = \text{COUNT}(\text{loan\_id} \mid \text{is\_default} \in \{0, 1\})$$
- **Unresolved Share (Censoring / Maturity Coverage KPI):**
  $$\text{Unresolved Share} = \frac{N_{\text{total}} - N_{\text{resolved}}}{N_{\text{total}}}$$
  *(Displayed alongside vintage charts so users can spot immature cohorts.)*
- **Total Funded Principal (Resolved):**
  $$\text{Total Funded} = \sum_{i \in \text{resolved}} \text{Funded Amount}_i$$
- **Average Loan Size (Resolved):**
  $$\text{Avg Loan Size} = \frac{\text{Total Funded}}{N_{\text{resolved}}}$$

### 3.2 Default & Credit Risk KPIs
- **Default Count:**
  $$N_{\text{default}} = \sum_{i \in \text{resolved}} \text{is\_default}_i$$
- **Default Rate (Loan-Count Weighted):**
  $$\text{Default Rate}_{\text{count}} = \frac{N_{\text{default}}}{N_{\text{resolved}}}$$
- **Defaulted Principal Volume:**
  $$\text{Defaulted Principal} = \sum_{i : \text{is\_default}_i = 1} \text{Funded Amount}_i$$
- **Default Rate (Dollar-Weighted / Exposure-Weighted):**
  $$\text{Default Rate}_{\text{dollar}} = \frac{\text{Defaulted Principal}}{\text{Total Funded}}$$
  *(Comparing count-weighted vs. dollar-weighted default rates reveals whether larger loans default more or less frequently than smaller loans.)*
- **Funded-Weighted Average Interest Rate:**
  $$\text{Weighted Avg Interest Rate} = \frac{\sum_{i \in \text{resolved}} \left(\text{Funded Amount}_i \times r_i\right)}{\text{Total Funded}}$$
  where $r_i$ is the origination interest rate as a decimal.

### 3.3 Loss & Recovery KPIs (Historical Portfolio Outcomes Only)
> [!WARNING]
> **Leakage Boundary:** The metrics in Section 3.3 depend on post-origination repayment and recovery amounts. Use them **strictly as retrospective outcome KPIs** to measure financial impact; never use them as inputs to risk rules or predictive scoring.

- **Net Principal Loss (per loan $i$):**
  $$\text{Net Principal Loss}_i = \max\left(0,\ \text{Funded Amount}_i - \text{Principal Repaid}_i - \text{Post-Charge-Off Recoveries}_i\right)$$
  *(Exact principal/recovery columns and whether collection recovery fees should be netted out will be confirmed upon inspecting `data/raw/`.)*
- **Portfolio Net Principal Loss:**
  $$\text{Total Net Principal Loss} = \sum_{i \in \text{resolved}} \text{Net Principal Loss}_i$$
- **Net Principal Loss Rate:**
  $$\text{Net Loss Rate} = \frac{\text{Total Net Principal Loss}}{\text{Total Funded}}$$
- **Loss Severity on Defaults (LGD Proxy):**
  $$\text{Loss Severity} = \frac{\sum_{i : \text{is\_default}_i = 1} \text{Net Principal Loss}_i}{\text{Defaulted Principal}}$$
- **Post-Charge-Off Recovery Rate (on Defaulted Principal):**
  $$\text{Recovery Rate} = \frac{\sum_{i : \text{is\_default}_i = 1} \text{Post-Charge-Off Recoveries}_i}{\text{Defaulted Principal}}$$

---

## 4. Origination-Time Information Boundary

To ensure that **Income Bands** and **Low / Medium / High Risk Rules** reflect underwriting decisions achievable at loan issuance, every rule input must be available **at or before origination**:

| Category | Allowed Inputs (Known at Issuance) | Prohibited Inputs (Post-Origination / Leakage) |
| :--- | :--- | :--- |
| **Loan Terms** | Loan/funded amount requested at issuance, term (`36` / `60` months), interest rate, scheduled installment, grade, sub-grade, purpose, issue date | Last payment date, next payment date, remaining outstanding principal |
| **Borrower Profile** | Annual income (and joint income if applicable), income verification status, employment length, home ownership, state/ZIP prefix | Hardship status/plans, debt settlement flags |
| **Credit Bureau (At Issuance)** | Origination FICO range, DTI at application, prior delinquencies (e.g., 24-month lookback), inquiries (6-month lookback), open/total credit lines, revolving utilization at issuance, public records | Last/current FICO pull after origination, total payments received, total principal/interest paid, recoveries, collection fees, loan status |

---

## 5. Income Bands (Origination-Time)

Income bands use the borrower's annual income recorded at loan origination (exact field—individual vs. joint `annual_inc_joint` for joint applications—will be finalized after inspecting `data/raw/`).

### 5.1 Annual Income Brackets
Brackets are mutually exclusive, exhaustive, and ordered for clean sorting in SQL and Power BI:

| Sort Order | Income Band Label | Annual Income Rule (USD) | Handling Notes |
| :---: | :--- | :--- | :--- |
| `1` | `Under $40k` | `annual_income > 0` and `annual_income < 40000` | Entry-level / lower-income segment |
| `2` | `$40k - <$70k` | `annual_income >= 40000` and `annual_income < 70000` | Lower-middle income segment |
| `3` | `$70k - <$100k` | `annual_income >= 70000` and `annual_income < 100000` | Upper-middle income segment |
| `4` | `$100k - <$150k` | `annual_income >= 100000` and `annual_income < 150000` | High-income segment |
| `5` | `$150k+` | `annual_income >= 150000` | Affluent segment |
| `6` | `Missing / Invalid` | `annual_income IS NULL` or `annual_income <= 0` | Explicit data-quality bucket; never silently dropped |

### 5.2 Complementary Origination Affordability Feature
In addition to raw income brackets, compute **Loan-to-Income (LTI) Ratio** strictly from origination fields:
$$\text{LTI} = \frac{\text{Funded Amount}}{\text{Annual Income}} \quad (\text{when Annual Income} > 0)$$
*(Income verification status—such as Verified, Source Verified, or Not Verified—should be kept as a slicer/dimension alongside income bands.)*

---

## 6. Origination Risk Rules (`Low` / `Medium` / `High`)

Risk bands classify each loan using **only origination-time attributes** and are evaluated in **strict top-to-bottom priority order** (`High` → `Medium` → `Low`) so every loan maps deterministically to exactly one tier in Python, SQL, and Power BI.

> [!NOTE]
> **Baseline Policy Thresholds:** The thresholds below represent standard credit-underwriting heuristics. Once `data/raw/` is inspected, we will validate whether all referenced bureau fields exist in the file and check observed default rates across the three tiers to confirm monotonic risk separation (`Low < Medium < High`).

### 6.1 Inputs (Origination-Time Only)
- `grade`: LendingClub credit grade (`A` through `G`)
- `term_months`: Loan term (`36` or `60`)
- `dti`: Debt-to-income ratio at application (percentage points, e.g., `20.0` for 20%)
- `fico_orig_low`: Lower bound of origination FICO range (if present in raw columns)
- `delinq_2yrs`: Number of 30+ days past-due incidences in the 24 months prior to origination
- `pub_rec`: Number of derogatory public records prior to origination
- `inq_last_6mths`: Number of credit inquiries in the 6 months prior to origination

### 6.2 Deterministic Priority Rules

#### Tier 1: `High` Risk (Evaluate First)
Assign `High` if **any** of the following hold:
1. **Missing Critical Underwriting Data:** `grade` is null/unknown, OR `fico_orig_low` is null (when FICO is present in the schema).
2. **Sub-Prime Credit Grade:** `grade IN ('E', 'F', 'G')`.
3. **Compounded Grade `D` Risk:** `grade = 'D'` **AND** (`term_months = 60` OR `dti >= 25` OR `dti IS NULL` OR `fico_orig_low < 680`).
4. **Low Origination Credit Score:** `fico_orig_low < 660`.
5. **High Debt Burden:** `dti >= 35` (or `dti IS NULL` when `grade NOT IN ('A', 'B')`).
6. **Prior Derogatory / Delinquency Stress:** (`delinq_2yrs >= 2` OR `pub_rec >= 1`) **AND** `grade IN ('C', 'D', 'E', 'F', 'G')`.

#### Tier 2: `Medium` Risk (Evaluate Second, if not `High`)
Assign `Medium` if **any** of the following hold:
1. **Mid-Tier Credit Grade:** `grade IN ('C', 'D')`.
2. **Stretched Grade `B` Profile:** `grade = 'B'` **AND** (`term_months = 60` OR `dti >= 20` OR `dti IS NULL` OR `fico_orig_low < 700` OR `delinq_2yrs >= 1`).
3. **Moderate Origination Credit Score:** `fico_orig_low >= 660` AND `fico_orig_low < 700`.
4. **Moderate Debt Burden:** `dti >= 20` AND `dti < 35`.
5. **Mild Bureau Activity Flags:** `delinq_2yrs >= 1` OR `inq_last_6mths >= 3` OR `pub_rec >= 1`.

#### Tier 3: `Low` Risk (Default Fallback, if neither `High` nor `Medium`)
Assign `Low` to all remaining loans. By elimination, every `Low` risk loan satisfies:
- `grade IN ('A', 'B')`
- `fico_orig_low >= 700` (if available)
- `dti < 20` (and non-null for grade `B`; if grade `A` has `dti IS NULL`, confirm handling after raw inspection)
- `delinq_2yrs = 0`, `pub_rec = 0`, and `inq_last_6mths < 3`
- If `grade = 'B'`, `term_months = 36`

### 6.3 Implementation & Validation Checklist (Next Steps)
1. **Schema Verification:** Confirm exact column names and units (e.g., whether `dti` is `0–100` or `0–1`, whether FICO at origination exists vs. post-origination `last_fico_range_*`) once the dataset is placed in `data/raw/`.
2. **Leakage Audit:** Verify no post-origination fields appear in any feature, income band, or risk rule.
3. **Empirical Sanity Check:** On resolved loans only, verify population distribution across `Low` / `Medium` / `High` and confirm observed `Default Rate (Count)` and `Default Rate (Dollar)` strictly increase across `Low < Medium < High`.
