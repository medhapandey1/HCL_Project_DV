"""
Reconciliation checks comparing Python (data/clean/loans_clean.csv) against Oracle
(fact_loan / vw_kpi_by_*) for loan counts, default counts, and default rates by:
  - grade
  - income_band
  - purpose

Supports two Oracle input modes:
  1. Direct Oracle connection via `oracledb` (--oracle-dsn or env ORACLE_DSN)
  2. Exported CSV files from sql/05_reconciliation_checks.sql (--oracle-dir)

Every mismatch is automatically diagnosed and written to docs/reconciliation_report.md.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import sys

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CLEAN_CSV = PROJECT_ROOT / "data" / "clean" / "loans_clean.csv"
DEFAULT_REPORT_MD = PROJECT_ROOT / "docs" / "reconciliation_report.md"

RATE_ROUNDING_TOLERANCE = 1e-6


@dataclass(frozen=True)
class DimensionSpec:
    name: str
    key_col: str
    oracle_csv_name: str
    oracle_sql: str


ORACLE_SUMMARY_SQL = """
SELECT
    COUNT(*) AS total_fact_rows,
    SUM(CASE WHEN is_resolved = 1 THEN 1 ELSE 0 END) AS resolved_loan_count,
    SUM(CASE WHEN is_resolved = 0 THEN 1 ELSE 0 END) AS unresolved_loan_count,
    SUM(CASE WHEN is_resolved = 1 THEN is_default ELSE 0 END) AS default_count,
    ROUND(
        SUM(CASE WHEN is_resolved = 1 THEN is_default ELSE 0 END)
        / NULLIF(SUM(CASE WHEN is_resolved = 1 THEN 1 ELSE 0 END), 0),
        8
    ) AS default_rate_exact
FROM fact_loan
"""

DIMENSIONS: tuple[DimensionSpec, ...] = (
    DimensionSpec(
        name="Grade",
        key_col="grade",
        oracle_csv_name="ora_by_grade.csv",
        oracle_sql="""
            SELECT
                grade,
                SUM(resolved_loans) AS loan_count,
                SUM(default_count) AS default_count,
                ROUND(SUM(default_count) / NULLIF(SUM(resolved_loans), 0), 8) AS default_rate
            FROM vw_kpi_by_grade
            GROUP BY grade
            ORDER BY MIN(grade_sort_order), grade
        """,
    ),
    DimensionSpec(
        name="Income Band",
        key_col="income_band_code",
        oracle_csv_name="ora_by_income_band.csv",
        oracle_sql="""
            SELECT
                income_band_code,
                income_band_label,
                resolved_loans AS loan_count,
                default_count,
                ROUND(default_count / NULLIF(resolved_loans, 0), 8) AS default_rate
            FROM vw_kpi_by_income_band
            ORDER BY income_band_sort_order
        """,
    ),
    DimensionSpec(
        name="Purpose",
        key_col="purpose_code",
        oracle_csv_name="ora_by_purpose.csv",
        oracle_sql="""
            SELECT
                purpose_code,
                purpose_label,
                resolved_loans AS loan_count,
                default_count,
                ROUND(default_count / NULLIF(resolved_loans, 0), 8) AS default_rate
            FROM vw_kpi_by_purpose
            ORDER BY resolved_loans DESC, purpose_code
        """,
    ),
)


def compute_python_aggregates(clean_df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """
    Compute resolved-loan counts, default counts, and default rates in Python
    using exact dimension key normalization matching sql/02_load_star_schema.sql.
    """
    df = clean_df.copy()
    df["is_resolved"] = pd.to_numeric(df["is_resolved"], errors="coerce").fillna(0).astype(int)
    df["is_default_num"] = pd.to_numeric(df["is_default"], errors="coerce")

    resolved = df.loc[(df["is_resolved"] == 1) & (df["is_default_num"].isin([0, 1]))].copy()
    resolved["is_default_int"] = resolved["is_default_num"].astype(int)

    # Normalize keys identically to dim_grade, dim_income_band, dim_purpose
    resolved["grade"] = (
        resolved["grade"]
        .fillna("UNKNOWN")
        .astype(str)
        .str.strip()
        .str.upper()
        .replace({"": "UNKNOWN", "<NA>": "UNKNOWN", "NAN": "UNKNOWN"})
    )
    resolved["income_band_code"] = (
        resolved["income_band_code"]
        .fillna("MISSING_INVALID")
        .astype(str)
        .str.strip()
        .str.upper()
        .replace({"": "MISSING_INVALID", "<NA>": "MISSING_INVALID", "NAN": "MISSING_INVALID"})
    )
    resolved["purpose_code"] = (
        resolved["purpose"]
        .fillna("unknown")
        .astype(str)
        .str.strip()
        .str.lower()
        .str.replace(r"\s+", "_", regex=True)
        .replace({"": "unknown", "<na>": "unknown", "nan": "unknown"})
    )

    summary = pd.DataFrame(
        [
            {
                "total_fact_rows": int(len(df)),
                "resolved_loan_count": int(len(resolved)),
                "unresolved_loan_count": int((df["is_resolved"] == 0).sum()),
                "default_count": int(resolved["is_default_int"].sum()),
                "default_rate_exact": (
                    float(resolved["is_default_int"].sum()) / len(resolved)
                    if len(resolved) > 0
                    else 0.0
                ),
            }
        ]
    )

    def agg_by(key_col: str) -> pd.DataFrame:
        grouped = (
            resolved.groupby(key_col, as_index=False, dropna=False)
            .agg(
                loan_count=("is_default_int", "size"),
                default_count=("is_default_int", "sum"),
            )
        )
        grouped["default_rate"] = grouped["default_count"] / grouped["loan_count"]
        return grouped

    return {
        "summary": summary,
        "grade": agg_by("grade"),
        "income_band_code": agg_by("income_band_code"),
        "purpose_code": agg_by("purpose_code"),
    }


def _normalize_oracle_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Lowercase Oracle column names (Oracle returns UPPERCASE by default)."""
    out = df.copy()
    out.columns = [str(c).strip().lower() for c in out.columns]
    return out


def load_oracle_from_csv_dir(oracle_dir: Path) -> dict[str, pd.DataFrame]:
    """Load pre-exported Oracle query results from CSV files."""
    if not oracle_dir.exists():
        raise FileNotFoundError(f"Oracle CSV directory does not exist: {oracle_dir}")

    results: dict[str, pd.DataFrame] = {}
    summary_path = oracle_dir / "ora_summary.csv"
    if summary_path.exists():
        results["summary"] = _normalize_oracle_columns(pd.read_csv(summary_path))

    for spec in DIMENSIONS:
        path = oracle_dir / spec.oracle_csv_name
        if not path.exists():
            raise FileNotFoundError(
                f"Expected Oracle export file not found: {path}. "
                "Run sql/05_reconciliation_checks.sql and export each query result."
            )
        df = _normalize_oracle_columns(pd.read_csv(path))
        results[spec.key_col] = df
    return results


def load_oracle_from_dsn(dsn: str, user: str, password: str) -> dict[str, pd.DataFrame]:
    """Execute reconciliation queries directly against Oracle using python-oracledb."""
    try:
        import oracledb  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "The 'oracledb' package is required for direct Oracle queries. "
            "Install it with `pip install oracledb` or export CSVs from "
            "sql/05_reconciliation_checks.sql and pass --oracle-dir."
        ) from exc

    results: dict[str, pd.DataFrame] = {}
    with oracledb.connect(user=user, password=password, dsn=dsn) as conn:
        results["summary"] = _normalize_oracle_columns(pd.read_sql(ORACLE_SUMMARY_SQL, conn))
        for spec in DIMENSIONS:
            results[spec.key_col] = _normalize_oracle_columns(pd.read_sql(spec.oracle_sql, conn))
    return results


def diagnose_mismatch(row: pd.Series, key_col: str) -> tuple[str, str]:
    """Classify check status and explain the most likely root cause of any mismatch."""
    py_cnt = row["loan_count_py"]
    ora_cnt = row["loan_count_ora"]
    py_def = row["default_count_py"]
    ora_def = row["default_count_ora"]
    rate_diff = row["abs_diff_default_rate"]

    if pd.isna(ora_cnt):
        key_val = str(row[key_col])
        if key_val in {"UNKNOWN", "unknown", "MISSING_INVALID"}:
            return (
                "MISMATCH",
                f"Key '{key_val}' exists in Python only: missing fallback row in Oracle dimension table or staging NULLs dropped on join.",
            )
        return (
            "MISMATCH",
            f"Key '{key_val}' exists in Python only: rows likely quarantined in stg_loan_quarantine, filtered out before Oracle load, or formatted differently.",
        )

    if pd.isna(py_cnt):
        key_val = str(row[key_col])
        return (
            "MISMATCH",
            f"Key '{key_val}' exists in Oracle only: stale/extra rows in fact_loan from a prior load, or NULL/empty values mapped to '{key_val}' only in Oracle.",
        )

    cnt_diff = int(py_cnt) - int(ora_cnt)
    def_diff = int(py_def) - int(ora_def)

    if cnt_diff == 0 and def_diff == 0:
        if pd.notna(rate_diff) and float(rate_diff) > RATE_ROUNDING_TOLERANCE:
            return (
                "MISMATCH",
                "Counts match exactly but default_rate differs > 1e-6: check Oracle ROUND precision or zero/NULL denominator handling.",
            )
        if pd.notna(rate_diff) and float(rate_diff) > 0:
            return (
                "ROUNDING_ONLY",
                "Counts match; small rate delta <= 1e-6 caused by Oracle ROUND(..., 6/8) formatting.",
            )
        return ("MATCH", "Exact match")

    causes: list[str] = []
    if cnt_diff != 0 and def_diff == 0:
        causes.append(
            "loan_count differs while default_count matches: likely unresolved loans (Current/Late/Issued) included on one side, "
            "duplicate loan_id rows in stg_loan_clean, or Fully Paid policy-exception spacing mismatch."
        )
    elif cnt_diff == 0 and def_diff != 0:
        causes.append(
            "loan_count matches while default_count differs: is_default mapping mismatch "
            "(e.g. 'Default' or 'Does not meet the credit policy. Status:Charged Off' handled differently)."
        )
    else:
        if key_col == "income_band_code":
            causes.append(
                "Both loan_count and default_count differ by income band: check annual_inc_joint coalescing "
                "(stg_loan_clean loaded directly without clean.py) or income bracket boundary comparison (< vs <=)."
            )
        elif key_col == "grade":
            causes.append(
                "Both loan_count and default_count differ by grade: check sub_grade->grade rollup, "
                "staging deduplication, or status quarantine counts in stg_loan_quarantine."
            )
        else:
            causes.append(
                "Both loan_count and default_count differ by purpose: check lowercase/underscore normalization, "
                "staging deduplication, or unresolved/quarantined loan filtering."
            )

    return ("MISMATCH", " ".join(causes))


def reconcile_dimension(
    py_df: pd.DataFrame,
    ora_df: pd.DataFrame,
    spec: DimensionSpec,
) -> pd.DataFrame:
    """Outer-join Python and Oracle aggregates on spec.key_col and diagnose differences."""
    left = py_df[[spec.key_col, "loan_count", "default_count", "default_rate"]].copy()
    right = ora_df[[spec.key_col, "loan_count", "default_count", "default_rate"]].copy()

    left[spec.key_col] = left[spec.key_col].astype(str).str.strip()
    right[spec.key_col] = right[spec.key_col].astype(str).str.strip()

    merged = pd.merge(
        left,
        right,
        on=spec.key_col,
        how="outer",
        suffixes=("_py", "_ora"),
    )

    for col in ("loan_count_py", "loan_count_ora", "default_count_py", "default_count_ora"):
        merged[col] = pd.to_numeric(merged[col], errors="coerce").astype("Int64")
    for col in ("default_rate_py", "default_rate_ora"):
        merged[col] = pd.to_numeric(merged[col], errors="coerce").astype("float64")

    merged["diff_loan_count"] = merged["loan_count_py"].fillna(0) - merged["loan_count_ora"].fillna(0)
    merged["diff_default_count"] = merged["default_count_py"].fillna(0) - merged["default_count_ora"].fillna(0)
    merged["diff_default_rate"] = merged["default_rate_py"] - merged["default_rate_ora"]
    merged["abs_diff_default_rate"] = merged["diff_default_rate"].abs()

    if merged.empty:
        merged["status"] = pd.Series(dtype="string")
        merged["mismatch_cause"] = pd.Series(dtype="string")
        return merged

    statuses_and_causes = merged.apply(lambda r: diagnose_mismatch(r, spec.key_col), axis=1)
    merged["status"] = [item[0] for item in statuses_and_causes]
    merged["mismatch_cause"] = [item[1] for item in statuses_and_causes]

    return merged.sort_values(
        by=["status", spec.key_col],
        ascending=[True, True],
    ).reset_index(drop=True)


def write_reconciliation_report(
    report_path: Path,
    comparisons: dict[str, pd.DataFrame],
    py_summary: pd.DataFrame,
    ora_summary: pd.DataFrame | None,
) -> int:
    """Write docs/reconciliation_report.md and return count of non-rounding mismatches."""
    run_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    mismatch_total = 0
    lines: list[str] = [
        "# Python vs. Oracle Reconciliation Report",
        "",
        f"- **Generated At:** `{run_ts}`",
        f"- **Rate Tolerance:** `{RATE_ROUNDING_TOLERANCE:.0e}` (differences within tolerance are classified as `ROUNDING_ONLY`)",
        "",
    ]

    if ora_summary is not None and not ora_summary.empty:
        py_row = py_summary.iloc[0]
        ora_row = ora_summary.iloc[0]
        lines.extend(
            [
                "## 1. Portfolio Totals Check",
                "",
                "| Metric | Python | Oracle | Delta (Py - Ora) |",
                "| :--- | ---: | ---: | ---: |",
                f"| Total Rows | {int(py_row['total_fact_rows']):,} | {int(ora_row['total_fact_rows']):,} | {int(py_row['total_fact_rows']) - int(ora_row['total_fact_rows']):+,} |",
                f"| Resolved Loans | {int(py_row['resolved_loan_count']):,} | {int(ora_row['resolved_loan_count']):,} | {int(py_row['resolved_loan_count']) - int(ora_row['resolved_loan_count']):+,} |",
                f"| Unresolved Loans | {int(py_row['unresolved_loan_count']):,} | {int(ora_row['unresolved_loan_count']):,} | {int(py_row['unresolved_loan_count']) - int(ora_row['unresolved_loan_count']):+,} |",
                f"| Default Count | {int(py_row['default_count']):,} | {int(ora_row['default_count']):,} | {int(py_row['default_count']) - int(ora_row['default_count']):+,} |",
                f"| Default Rate | {float(py_row['default_rate_exact']):.6f} | {float(ora_row['default_rate_exact']):.6f} | {float(py_row['default_rate_exact']) - float(ora_row['default_rate_exact']):+.6f} |",
                "",
            ]
        )

    for idx, spec in enumerate(DIMENSIONS, start=2):
        df = comparisons[spec.key_col]
        mismatches = df.loc[df["status"] == "MISMATCH"]
        mismatch_total += len(mismatches)

        lines.extend(
            [
                f"## {idx}. Reconciliation by {spec.name} (`{spec.key_col}`)",
                "",
                f"- **Groups Checked:** `{len(df)}` | **Exact/Rounding Matches:** `{len(df) - len(mismatches)}` | **Mismatches:** `{len(mismatches)}`",
                "",
                f"| `{spec.key_col}` | Py Loans | Ora Loans | Loan Diff | Py Defaults | Ora Defaults | Def Diff | Py Rate | Ora Rate | Status | Cause / Note |",
                "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :--- |",
            ]
        )
        for _, r in df.iterrows():
            py_l = "NULL" if pd.isna(r["loan_count_py"]) else f"{int(r['loan_count_py']):,}"
            ora_l = "NULL" if pd.isna(r["loan_count_ora"]) else f"{int(r['loan_count_ora']):,}"
            py_d = "NULL" if pd.isna(r["default_count_py"]) else f"{int(r['default_count_py']):,}"
            ora_d = "NULL" if pd.isna(r["default_count_ora"]) else f"{int(r['default_count_ora']):,}"
            py_r = "NULL" if pd.isna(r["default_rate_py"]) else f"{float(r['default_rate_py']):.6f}"
            ora_r = "NULL" if pd.isna(r["default_rate_ora"]) else f"{float(r['default_rate_ora']):.6f}"
            lines.append(
                f"| `{r[spec.key_col]}` | {py_l} | {ora_l} | {int(r['diff_loan_count']):+,} | "
                f"{py_d} | {ora_d} | {int(r['diff_default_count']):+,} | "
                f"{py_r} | {ora_r} | {r['status']} | {r['mismatch_cause']} |"
            )
        lines.append("")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return mismatch_total


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare loan counts, default counts, and default rates between Python and Oracle."
    )
    parser.add_argument("--clean-csv", type=Path, default=DEFAULT_CLEAN_CSV)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_MD)
    parser.add_argument(
        "--export-py-dir",
        type=Path,
        default=None,
        help="Optional directory to export Python aggregate CSVs for manual/SQL inspection.",
    )
    parser.add_argument(
        "--oracle-dir",
        type=Path,
        default=None,
        help="Directory containing exported Oracle CSVs (ora_summary.csv, ora_by_grade.csv, ora_by_income_band.csv, ora_by_purpose.csv).",
    )
    parser.add_argument("--oracle-dsn", default=os.getenv("ORACLE_DSN"))
    parser.add_argument("--oracle-user", default=os.getenv("ORACLE_USER"))
    parser.add_argument("--oracle-password", default=os.getenv("ORACLE_PASSWORD"))
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.clean_csv.exists():
        raise FileNotFoundError(
            f"Clean CSV not found at {args.clean_csv}. Run `python python/clean.py` first."
        )

    clean_df = pd.read_csv(args.clean_csv, low_memory=False)
    py_aggs = compute_python_aggregates(clean_df)

    if args.export_py_dir is not None:
        args.export_py_dir.mkdir(parents=True, exist_ok=True)
        for name, frame in py_aggs.items():
            frame.to_csv(args.export_py_dir / f"py_{name}.csv", index=False)

    if args.oracle_dir is not None:
        ora_aggs = load_oracle_from_csv_dir(args.oracle_dir)
    elif args.oracle_dsn and args.oracle_user and args.oracle_password:
        ora_aggs = load_oracle_from_dsn(args.oracle_dsn, args.oracle_user, args.oracle_password)
    else:
        raise ValueError(
            "Provide either --oracle-dir (exported CSVs from sql/05_reconciliation_checks.sql) "
            "or --oracle-dsn with --oracle-user and --oracle-password."
        )

    comparisons = {
        spec.key_col: reconcile_dimension(py_aggs[spec.key_col], ora_aggs[spec.key_col], spec)
        for spec in DIMENSIONS
    }
    mismatch_count = write_reconciliation_report(
        report_path=args.report,
        comparisons=comparisons,
        py_summary=py_aggs["summary"],
        ora_summary=ora_aggs.get("summary"),
    )

    print(f"Reconciliation report written to {args.report} (mismatches: {mismatch_count})")
    return 1 if mismatch_count > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
