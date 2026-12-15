"""
Data cleaning and quality auditing pipeline for LendingClub accepted loans.

Implements the target mapping, origination-time income bands, deterministic
Low/Medium/High risk rules, and outlier-flagging policy defined in:
  - docs/problem_and_kpis.md
  - docs/star_schema.md

Outputs:
  - data/clean/loans_clean.csv
  - data/clean/loans_quarantine.csv (only when unrecognized/null statuses exist)
  - docs/data_quality_report.md (with exact row counts before & after each rule)
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
import sys
from typing import Iterable

import numpy as np
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw"
DEFAULT_CLEAN_CSV = PROJECT_ROOT / "data" / "clean" / "loans_clean.csv"
DEFAULT_QUARANTINE_CSV = PROJECT_ROOT / "data" / "clean" / "loans_quarantine.csv"
DEFAULT_REPORT_MD = PROJECT_ROOT / "docs" / "data_quality_report.md"

SUPPORTED_EXTENSIONS = (".csv", ".csv.gz", ".gz")

# Column alias mapping: canonical_name -> ordered list of candidate raw column names
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "loan_id": ("loan_id", "id"),
    "issue_date": ("issue_date", "issue_d"),
    "grade": ("grade",),
    "sub_grade": ("sub_grade",),
    "purpose": ("purpose",),
    "term": ("term_months", "term"),
    "home_ownership": ("home_ownership",),
    "verification_status": ("verification_status",),
    "emp_length": ("emp_length_years", "emp_length"),
    "addr_state": ("addr_state",),
    "application_type": ("application_type",),
    "loan_amount": ("loan_amount", "loan_amnt"),
    "funded_amount": ("funded_amount", "funded_amnt"),
    "int_rate": ("int_rate",),
    "installment": ("installment",),
    "annual_income": ("annual_income", "annual_inc"),
    "annual_inc_joint": ("annual_inc_joint",),
    "dti": ("dti",),
    "dti_joint": ("dti_joint",),
    "fico_orig_low": ("fico_orig_low", "fico_range_low"),
    "fico_orig_high": ("fico_orig_high", "fico_range_high"),
    "delinq_2yrs": ("delinq_2yrs",),
    "pub_rec": ("pub_rec",),
    "inq_last_6mths": ("inq_last_6mths",),
    "loan_status_raw": ("loan_status_raw", "loan_status"),
    "principal_repaid": ("principal_repaid", "total_rec_prncp"),
    "recoveries": ("recoveries",),
}

# Normalized status mapping (case-insensitive, whitespace collapsed, colon spacing normalized)
STATUS_MAP: dict[str, tuple[str, int, int | None, int]] = {
    # normalized_key: (loan_status_std, is_resolved, is_default, credit_policy_met)
    "FULLY PAID": ("Fully Paid", 1, 0, 1),
    "CHARGED OFF": ("Charged Off", 1, 1, 1),
    "DEFAULT": ("Default", 1, 1, 1),
    "DOES NOT MEET THE CREDIT POLICY. STATUS:FULLY PAID": (
        "Fully Paid (Policy Exception)",
        1,
        0,
        0,
    ),
    "DOES NOT MEET THE CREDIT POLICY. STATUS:CHARGED OFF": (
        "Charged Off (Policy Exception)",
        1,
        1,
        0,
    ),
    "CURRENT": ("Current", 0, None, 1),
    "IN GRACE PERIOD": ("In Grace Period", 0, None, 1),
    "LATE (16-30 DAYS)": ("Late (16-30 days)", 0, None, 1),
    "LATE (31-120 DAYS)": ("Late (31-120 days)", 0, None, 1),
    "ISSUED": ("Issued", 0, None, 1),
}


@dataclass(frozen=True)
class RuleAuditEntry:
    """Tracks exact row counts before and after a single cleaning or flagging rule."""

    step: int
    rule_name: str
    action_type: str
    rows_before: int
    rows_after: int
    rows_affected: int
    details: str

    @property
    def rows_delta(self) -> int:
        return self.rows_after - self.rows_before


def discover_raw_dataset(raw_dir: Path) -> Path:
    """Locate a single raw dataset file inside data/raw/."""
    if not raw_dir.exists():
        raise FileNotFoundError(f"Raw data directory does not exist: {raw_dir}")

    candidates = sorted(
        p
        for p in raw_dir.iterdir()
        if p.is_file()
        and p.name != ".gitkeep"
        and any(p.name.lower().endswith(ext) for ext in SUPPORTED_EXTENSIONS)
    )
    if not candidates:
        raise FileNotFoundError(
            f"No CSV/CSV.GZ dataset found in {raw_dir}. "
            "Place the LendingClub accepted loans file in data/raw/ or pass --input."
        )
    if len(candidates) > 1:
        names = ", ".join(p.name for p in candidates)
        raise ValueError(
            f"Multiple dataset files found in {raw_dir} ({names}). "
            "Pass --input explicitly to select one file."
        )
    return candidates[0]


def standardize_raw_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Map raw LendingClub column names to canonical schema names without dropping extras."""
    lower_lookup = {str(col).strip().lower(): col for col in df.columns}
    rename_map: dict[str, str] = {}
    for canonical, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in lower_lookup:
                raw_col = lower_lookup[alias]
                if raw_col not in rename_map:
                    rename_map[raw_col] = canonical
                break

    df = df.rename(columns=rename_map)

    # Ensure every expected canonical column exists (as NA if absent in source)
    for canonical in COLUMN_ALIASES:
        if canonical not in df.columns:
            df[canonical] = pd.NA

    return df


def parse_term_months(series: pd.Series) -> pd.Series:
    """Extract integer term in months (e.g., ' 36 months' -> 36)."""
    extracted = series.astype("string").str.extract(r"(\d+)", expand=False)
    return pd.to_numeric(extracted, errors="coerce").astype("Int64")


def parse_emp_length(series: pd.Series) -> pd.Series:
    """Parse employment length strings ('< 1 year', '10+ years', '3 years') into numeric years."""
    cleaned = series.astype("string").str.strip().str.lower()
    result = pd.Series(np.nan, index=series.index, dtype="float64")

    is_lt_one = cleaned.str.contains(r"<\s*1", regex=True, na=False)
    is_ten_plus = cleaned.str.contains(r"10\s*\+", regex=True, na=False)
    digits = pd.to_numeric(cleaned.str.extract(r"(\d+)", expand=False), errors="coerce")

    result = digits.astype("float64")
    result = result.where(~is_ten_plus, 10.0)
    result = result.where(~is_lt_one, 0.5)
    return result


def parse_int_rate_decimal(series: pd.Series) -> pd.Series:
    """Parse interest rate strings or percentages into decimal fractions (12.50% -> 0.125)."""
    cleaned = series.fillna("").astype(str).str.replace("%", "", regex=False).str.strip()
    numeric = pd.to_numeric(cleaned, errors="coerce").astype("float64")
    # Convert percentage points (> 1.0) to decimal fraction
    return pd.Series(
        np.where(numeric > 1.0, numeric / 100.0, numeric),
        index=series.index,
        dtype="float64",
    )


def parse_issue_date(series: pd.Series) -> pd.Series:
    """Parse LendingClub issue_d values (e.g., 'Dec-2015' or ISO dates) to month-start dates."""
    parsed = pd.to_datetime(series, format="%b-%Y", errors="coerce")
    short = parsed.isna() & series.notna()
    if short.any():  # two-digit year, e.g. 'Dec-11'
        parsed.loc[short] = pd.to_datetime(series.loc[short], format="%b-%y", errors="coerce")
    fallback_mask = parsed.isna() & series.notna()
    if fallback_mask.any():
        parsed.loc[fallback_mask] = pd.to_datetime(series.loc[fallback_mask], errors="coerce")
    return parsed.dt.to_period("M").dt.to_timestamp()


def normalize_status_key(series: pd.Series) -> pd.Series:
    """Normalize loan_status_raw for resilient lookup across spacing/casing inconsistencies."""
    s = series.astype("string").str.strip()
    s = s.str.replace(r"\s+", " ", regex=True)
    s = s.str.replace(r"\s*:\s*", ":", regex=True)
    return s.str.upper()


def assign_income_bands(annual_income: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Assign mutually exclusive origination income band codes and display labels."""
    inc = pd.to_numeric(annual_income, errors="coerce").astype("float64")
    conditions = [
        inc.isna() | (inc <= 0),
        inc < 40_000,
        inc < 70_000,
        inc < 100_000,
        inc < 150_000,
        inc >= 150_000,
    ]
    codes = [
        "MISSING_INVALID",
        "UNDER_40K",
        "40K_70K",
        "70K_100K",
        "100K_150K",
        "150K_PLUS",
    ]
    labels = [
        "Missing / Invalid",
        "Under $40k",
        "$40k - <$70k",
        "$70k - <$100k",
        "$100k - <$150k",
        "$150k+",
    ]
    band_code = pd.Series(
        np.select(conditions, codes, default="MISSING_INVALID"),
        index=annual_income.index,
        dtype="string",
    )
    band_label = pd.Series(
        np.select(conditions, labels, default="Missing / Invalid"),
        index=annual_income.index,
        dtype="string",
    )
    return band_code, band_label


def assign_risk_band(df: pd.DataFrame, fico_available: bool = True) -> pd.Series:
    """
    Classify loans into Low / Medium / High using ONLY origination-time attributes.
    Evaluated in strict priority order: High -> Medium -> Low.
    Matches docs/problem_and_kpis.md Section 6.2 and sql/02_load_star_schema.sql.
    """
    grade = df["grade"].fillna("").astype(str).str.strip().str.upper()
    term = pd.to_numeric(df["term_months"], errors="coerce").astype("float64")
    dti = pd.to_numeric(df["dti"], errors="coerce").astype("float64")
    fico = pd.to_numeric(df["fico_orig_low"], errors="coerce").astype("float64")
    delinq = pd.to_numeric(df["delinq_2yrs"], errors="coerce").astype("float64").fillna(0.0)
    pub_rec = pd.to_numeric(df["pub_rec"], errors="coerce").astype("float64").fillna(0.0)
    inq_6m = pd.to_numeric(df["inq_last_6mths"], errors="coerce").astype("float64").fillna(0.0)

    valid_grades = {"A", "B", "C", "D", "E", "F", "G"}

    is_high = (
        (grade == "")
        | (~grade.isin(valid_grades))
        | (fico.isna() & fico_available)  # only when the source file has FICO
        | grade.isin(["E", "F", "G"])
        | ((grade == "D") & ((term == 60) | (dti >= 25) | dti.isna() | (fico < 680)))
        | (fico < 660)
        | (dti >= 35)
        | (dti.isna() & (~grade.isin(["A", "B"])))
        | (((delinq >= 2) | (pub_rec >= 1)) & grade.isin(["C", "D", "E", "F", "G"]))
    ).to_numpy(dtype=bool)

    is_medium = (
        (~is_high)
        & (
            grade.isin(["C", "D"])
            | (
                (grade == "B")
                & ((term == 60) | (dti >= 20) | dti.isna() | (fico < 700) | (delinq >= 1))
            )
            | ((fico >= 660) & (fico < 700))
            | ((dti >= 20) & (dti < 35))
            | ((delinq >= 1) | (inq_6m >= 3) | (pub_rec >= 1))
        ).to_numpy(dtype=bool)
    )

    risk = np.where(is_high, "High", np.where(is_medium, "Medium", "Low"))
    return pd.Series(risk, index=df.index, dtype="string")


def run_cleaning_pipeline(
    input_path: Path,
    clean_csv_path: Path,
    quarantine_csv_path: Path,
    report_md_path: Path,
) -> tuple[pd.DataFrame, list[RuleAuditEntry]]:
    """Execute all cleaning, flagging, and auditing steps and persist outputs."""
    audit: list[RuleAuditEntry] = []
    step_no = 0

    def record(
        rule_name: str,
        action_type: str,
        before: int,
        after: int,
        affected: int,
        details: str,
    ) -> None:
        nonlocal step_no
        step_no += 1
        audit.append(
            RuleAuditEntry(
                step=step_no,
                rule_name=rule_name,
                action_type=action_type,
                rows_before=before,
                rows_after=after,
                rows_affected=affected,
                details=details,
            )
        )

    # 1. Load raw CSV
    raw_df = pd.read_csv(input_path, low_memory=False)
    df = standardize_raw_columns(raw_df)
    record(
        rule_name="Load raw CSV",
        action_type="Ingest",
        before=len(df),
        after=len(df),
        affected=len(df),
        details=f"Loaded `{input_path.name}` with {raw_df.shape[1]} source columns.",
    )

    # 2. Remove non-data footer/blank rows (e.g., LendingClub summary footers)
    before_rows = len(df)
    id_str = df["loan_id"].fillna("").astype(str).str.strip()
    is_footer_or_blank = (
        (id_str == "")
        | id_str.str.lower().str.startswith("total amount funded")
        | id_str.str.lower().str.startswith("loans that do not meet")
    ) & df["loan_status_raw"].isna()
    df = df.loc[~is_footer_or_blank].copy()
    removed_footer = before_rows - len(df)
    record(
        rule_name="Drop non-data footer/blank rows",
        action_type="Filter",
        before=before_rows,
        after=len(df),
        affected=removed_footer,
        details="Removed trailing metadata/summary rows lacking loan_id and loan_status.",
    )

    # 3. Deduplicate by loan_id (keep first)
    before_rows = len(df)
    df["loan_id"] = df["loan_id"].astype("string").str.strip()
    has_id = (df["loan_id"].notna() & (df["loan_id"] != "")).fillna(False).astype(bool)
    dup_mask = has_id & df.duplicated(subset=["loan_id"], keep="first")
    df = df.loc[~dup_mask].copy()
    removed_dups = before_rows - len(df)
    record(
        rule_name="Deduplicate by loan_id",
        action_type="Filter",
        before=before_rows,
        after=len(df),
        affected=removed_dups,
        details="Dropped exact duplicate loan_id records (keep='first').",
    )

    # 4. Parse numeric, date, and categorical origination fields
    before_rows = len(df)
    df["issue_date"] = parse_issue_date(df["issue_date"])
    df["grade"] = df["grade"].astype("string").str.strip().str.upper()
    df["sub_grade"] = df["sub_grade"].astype("string").str.strip().str.upper()
    df["purpose"] = (
        df["purpose"]
        .astype("string")
        .str.strip()
        .str.lower()
        .str.replace(r"\s+", "_", regex=True)
    )
    df["term_months"] = parse_term_months(df["term"])
    df["home_ownership"] = df["home_ownership"].astype("string").str.strip().str.upper()
    df["verification_status"] = df["verification_status"].astype("string").str.strip()
    df["emp_length_years"] = parse_emp_length(df["emp_length"])
    df["addr_state"] = df["addr_state"].astype("string").str.strip().str.upper()
    df["application_type"] = df["application_type"].astype("string").str.strip()

    numeric_cols = [
        "loan_amount",
        "funded_amount",
        "installment",
        "annual_income",
        "annual_inc_joint",
        "dti",
        "dti_joint",
        "fico_orig_low",
        "fico_orig_high",
        "delinq_2yrs",
        "pub_rec",
        "inq_last_6mths",
        "principal_repaid",
        "recoveries",
    ]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    df["int_rate"] = parse_int_rate_decimal(df["int_rate"])

    # Coalesce joint income/DTI only if primary individual field is missing on Joint App
    is_joint = df["application_type"].fillna("").astype(str).str.lower().str.contains("joint", regex=False)
    used_joint_inc = is_joint & (df["annual_income"].isna() | (df["annual_income"] <= 0)) & (df["annual_inc_joint"] > 0)
    df.loc[used_joint_inc, "annual_income"] = df.loc[used_joint_inc, "annual_inc_joint"]

    used_joint_dti = is_joint & df["dti"].isna() & df["dti_joint"].notna()
    df.loc[used_joint_dti, "dti"] = df.loc[used_joint_dti, "dti_joint"]

    record(
        rule_name="Standardize types & parse origination fields",
        action_type="Transform",
        before=before_rows,
        after=len(df),
        affected=int(used_joint_inc.sum() + used_joint_dti.sum()),
        details=(
            "Parsed dates, terms, interest rates (decimal), employment length, and "
            "numeric fields; coalesced joint income/DTI where primary values were absent."
        ),
    )

    # 5. Handle inconsistent status codes & quarantine unrecognized/null statuses
    before_rows = len(df)
    status_norm = normalize_status_key(df["loan_status_raw"])
    mapped = status_norm.map(STATUS_MAP)
    valid_status_mask = mapped.notna()

    quarantine_df = df.loc[~valid_status_mask, ["loan_id", "loan_status_raw"]].copy()
    if not quarantine_df.empty:
        quarantine_df["quarantine_reason"] = "Unrecognized or NULL loan_status_raw"

    df = df.loc[valid_status_mask].copy()
    mapped_valid = status_norm.loc[valid_status_mask].map(STATUS_MAP)
    df["loan_status_std"] = pd.Series([m[0] for m in mapped_valid], index=df.index, dtype="string")
    df["is_resolved"] = pd.Series([m[1] for m in mapped_valid], index=df.index, dtype="Int64")
    df["is_default"] = pd.Series([m[2] for m in mapped_valid], index=df.index, dtype="Int64")
    df["credit_policy_met"] = pd.Series([m[3] for m in mapped_valid], index=df.index, dtype="Int64")

    quarantined_count = before_rows - len(df)
    record(
        rule_name="Normalize & validate loan_status codes",
        action_type="Quarantine",
        before=before_rows,
        after=len(df),
        affected=quarantined_count,
        details=(
            "Normalized whitespace/casing/colon spacing, mapped policy-exception variants, "
            "and quarantined unrecognized or NULL loan_status rows."
        ),
    )

    # 6. Handle missing/invalid income & extreme income outliers (FLAG ONLY, do not delete)
    before_rows = len(df)
    df["flag_missing_income"] = df["annual_income"].isna() | (df["annual_income"] <= 0)
    valid_inc = df.loc[~df["flag_missing_income"], "annual_income"]
    if not valid_inc.empty:
        q1_inc, q3_inc = valid_inc.quantile([0.25, 0.75])
        iqr_inc = q3_inc - q1_inc
        upper_inc_fence = float(q3_inc + 3.0 * iqr_inc)
        p995_inc = float(valid_inc.quantile(0.995))
        inc_threshold = max(upper_inc_fence, p995_inc)
    else:
        inc_threshold = float("inf")
    df["flag_extreme_income"] = (~df["flag_missing_income"]) & (df["annual_income"] > inc_threshold)
    df["income_band_code"], df["income_band_label"] = assign_income_bands(df["annual_income"])

    flagged_income = int((df["flag_missing_income"] | df["flag_extreme_income"]).sum())
    record(
        rule_name="Handle missing & extreme annual_income",
        action_type="Flag Only",
        before=before_rows,
        after=len(df),
        affected=flagged_income,
        details=(
            f"Missing/<=0 income rows ({int(df['flag_missing_income'].sum()):,}) routed to "
            f"'Missing / Invalid'; extreme income > ${inc_threshold:,.2f} "
            f"({int(df['flag_extreme_income'].sum()):,}) flagged without deletion."
        ),
    )

    # 7. Handle extreme/invalid loan amounts & DTI outliers (FLAG ONLY, do not delete)
    before_rows = len(df)
    df["flag_invalid_loan_amount"] = (
        df["loan_amount"].isna()
        | (df["loan_amount"] <= 0)
        | df["funded_amount"].isna()
        | (df["funded_amount"] <= 0)
    )
    valid_amt = df.loc[~df["flag_invalid_loan_amount"], "funded_amount"]
    if not valid_amt.empty:
        q1_amt, q3_amt = valid_amt.quantile([0.25, 0.75])
        iqr_amt = q3_amt - q1_amt
        upper_amt_fence = float(q3_amt + 1.5 * iqr_amt)
    else:
        upper_amt_fence = float("inf")

    df["flag_outlier_loan_amount"] = (~df["flag_invalid_loan_amount"]) & (
        (df["funded_amount"] > upper_amt_fence)
        | (df["loan_amount"] > upper_amt_fence)
        | (df["funded_amount"] > df["loan_amount"] * 1.05)
    )
    df["flag_outlier_dti"] = df["dti"].notna() & ((df["dti"] < 0) | (df["dti"] > 100))
    df["has_any_outlier_or_dq_flag"] = (
        df["flag_missing_income"]
        | df["flag_extreme_income"]
        | df["flag_invalid_loan_amount"]
        | df["flag_outlier_loan_amount"]
        | df["flag_outlier_dti"]
    )

    flagged_amt_dti = int(
        (
            df["flag_invalid_loan_amount"]
            | df["flag_outlier_loan_amount"]
            | df["flag_outlier_dti"]
        ).sum()
    )
    record(
        rule_name="Flag extreme loan amounts & DTI outliers",
        action_type="Flag Only",
        before=before_rows,
        after=len(df),
        affected=flagged_amt_dti,
        details=(
            f"Retained all rows; flagged invalid amounts ({int(df['flag_invalid_loan_amount'].sum()):,}), "
            f"extreme amounts > ${upper_amt_fence:,.2f} or funded>loan ({int(df['flag_outlier_loan_amount'].sum()):,}), "
            f"and DTI outside [0, 100] ({int(df['flag_outlier_dti'].sum()):,})."
        ),
    )

    # 8. Compute origination LTI, risk_band, and retrospective net_principal_loss
    before_rows = len(df)
    valid_lti = ((df["annual_income"] > 0) & df["funded_amount"].notna()).to_numpy(dtype=bool)
    df["lti_ratio"] = np.where(valid_lti, (df["funded_amount"] / df["annual_income"]).round(4), np.nan)
    has_fico = any(str(c).strip().lower() in COLUMN_ALIASES["fico_orig_low"] for c in raw_df.columns)
    df["risk_band"] = assign_risk_band(df, fico_available=has_fico)

    net_loss_calc = np.maximum(
        0.0,
        df["funded_amount"].fillna(0.0)
        - df["principal_repaid"].fillna(0.0)
        - df["recoveries"].fillna(0.0),
    )
    is_resolved_mask = (df["is_resolved"].fillna(0) == 1).to_numpy(dtype=bool)
    df["net_principal_loss"] = np.where(is_resolved_mask, net_loss_calc.round(2), np.nan)
    record(
        rule_name="Derive LTI, origination risk_band, and net_principal_loss",
        action_type="Enrich",
        before=before_rows,
        after=len(df),
        affected=len(df),
        details="Computed origination LTI, Low/Medium/High risk_band, and net_principal_loss on resolved loans.",
    )

    # Select canonical clean columns for export (matches sql/01_ddl.sql staging + flags)
    export_cols = [
        "loan_id",
        "issue_date",
        "grade",
        "sub_grade",
        "purpose",
        "term_months",
        "home_ownership",
        "verification_status",
        "emp_length_years",
        "addr_state",
        "application_type",
        "loan_amount",
        "funded_amount",
        "int_rate",
        "installment",
        "annual_income",
        "income_band_code",
        "income_band_label",
        "dti",
        "lti_ratio",
        "fico_orig_low",
        "fico_orig_high",
        "delinq_2yrs",
        "pub_rec",
        "inq_last_6mths",
        "risk_band",
        "loan_status_raw",
        "loan_status_std",
        "is_resolved",
        "is_default",
        "credit_policy_met",
        "principal_repaid",
        "recoveries",
        "net_principal_loss",
        "flag_missing_income",
        "flag_extreme_income",
        "flag_invalid_loan_amount",
        "flag_outlier_loan_amount",
        "flag_outlier_dti",
        "has_any_outlier_or_dq_flag",
    ]
    clean_out = df[export_cols].copy()

    # Persist outputs
    clean_csv_path.parent.mkdir(parents=True, exist_ok=True)
    clean_out.to_csv(clean_csv_path, index=False, date_format="%Y-%m-%d")

    if not quarantine_df.empty:
        quarantine_csv_path.parent.mkdir(parents=True, exist_ok=True)
        quarantine_df.to_csv(quarantine_csv_path, index=False)

    write_quality_report(
        report_path=report_md_path,
        input_path=input_path,
        clean_csv_path=clean_csv_path,
        quarantine_csv_path=quarantine_csv_path,
        quarantine_count=len(quarantine_df),
        clean_df=clean_out,
        audit=audit,
    )

    return clean_out, audit


def _display_path(path: Path) -> str:
    try:
        return path.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(path)


def write_quality_report(
    report_path: Path,
    input_path: Path,
    clean_csv_path: Path,
    quarantine_csv_path: Path,
    quarantine_count: int,
    clean_df: pd.DataFrame,
    audit: Iterable[RuleAuditEntry],
) -> None:
    """Generate docs/data_quality_report.md solely from observed DataFrame statistics."""
    run_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    audit_list = list(audit)

    lines: list[str] = [
        "# Data Quality Report",
        "",
        f"- **Generated At:** `{run_ts}`",
        f"- **Source File:** `{input_path.name}`",
        f"- **Clean Output:** `{_display_path(clean_csv_path)}` (`{len(clean_df):,}` rows)",
        f"- **Quarantine Output:** `{_display_path(quarantine_csv_path)}` (`{quarantine_count:,}` rows)",
        "",
        "---",
        "",
        "## 1. Rule-by-Rule Row Counts (Before & After)",
        "",
        "| Step | Rule | Action | Rows Before | Rows After | Delta | Rows Affected / Flagged | Notes |",
        "| :---: | :--- | :--- | ---: | ---: | ---: | ---: | :--- |",
    ]
    for entry in audit_list:
        lines.append(
            f"| {entry.step} | {entry.rule_name} | {entry.action_type} | "
            f"{entry.rows_before:,} | {entry.rows_after:,} | {entry.rows_delta:+,} | "
            f"{entry.rows_affected:,} | {entry.details} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 2. Outlier & Missingness Flags (Retained Rows)",
            "",
            "| Flag Column | Flagged Rows | Share of Clean Rows |",
            "| :--- | ---: | ---: |",
        ]
    )
    flag_cols = [
        "flag_missing_income",
        "flag_extreme_income",
        "flag_invalid_loan_amount",
        "flag_outlier_loan_amount",
        "flag_outlier_dti",
        "has_any_outlier_or_dq_flag",
    ]
    total_clean = len(clean_df)
    for col in flag_cols:
        cnt = int(clean_df[col].sum())
        pct = (cnt / total_clean * 100.0) if total_clean else 0.0
        lines.append(f"| `{col}` | {cnt:,} | {pct:.2f}% |")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 3. Standardized Loan Status Breakdown",
            "",
            "| Standardized Status | Resolved? | Default? | Credit Policy Met? | Row Count |",
            "| :--- | :---: | :---: | :---: | ---: |",
        ]
    )
    status_summary = (
        clean_df.groupby(
            ["loan_status_std", "is_resolved", "is_default", "credit_policy_met"],
            dropna=False,
        )
        .size()
        .reset_index(name="row_count")
        .sort_values("row_count", ascending=False)
    )
    for _, row in status_summary.iterrows():
        is_def = "NULL" if pd.isna(row["is_default"]) else str(int(row["is_default"]))
        lines.append(
            f"| `{row['loan_status_std']}` | {int(row['is_resolved'])} | {is_def} | "
            f"{int(row['credit_policy_met'])} | {int(row['row_count']):,} |"
        )

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Clean LendingClub accepted loans CSV and generate data quality report."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Path to raw CSV/CSV.GZ file (defaults to auto-discovering data/raw/).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_CLEAN_CSV,
        help=f"Path to clean CSV output (default: {DEFAULT_CLEAN_CSV}).",
    )
    parser.add_argument(
        "--quarantine",
        type=Path,
        default=DEFAULT_QUARANTINE_CSV,
        help=f"Path to quarantine CSV output (default: {DEFAULT_QUARANTINE_CSV}).",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=DEFAULT_REPORT_MD,
        help=f"Path to Markdown data quality report (default: {DEFAULT_REPORT_MD}).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    input_path = args.input if args.input is not None else discover_raw_dataset(DEFAULT_RAW_DIR)
    clean_df, audit = run_cleaning_pipeline(
        input_path=input_path,
        clean_csv_path=args.output,
        quarantine_csv_path=args.quarantine,
        report_md_path=args.report,
    )
    print(f"Cleaned rows saved to {args.output} ({len(clean_df):,} rows)")
    print(f"Data quality report written to {args.report} ({len(audit)} steps logged)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
