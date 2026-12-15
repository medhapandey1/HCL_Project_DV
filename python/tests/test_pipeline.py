"""
Unit tests for cleaning rules, KPI formulas, origination risk bands, and
Python-vs-Oracle reconciliation logic.
"""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd


PYTHON_DIR = Path(__file__).resolve().parent.parent
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import clean  # noqa: E402
import kpis  # noqa: E402
import reconcile_oracle  # noqa: E402


def _make_loan_row(**overrides: object) -> dict[str, object]:
    """Return a clean baseline origination-compliant loan record for unit tests."""
    base: dict[str, object] = {
        "id": "L-1001",
        "issue_d": "Jan-2016",
        "grade": "A",
        "sub_grade": "A1",
        "purpose": "debt_consolidation",
        "term": " 36 months",
        "home_ownership": "MORTGAGE",
        "verification_status": "Verified",
        "emp_length": "5 years",
        "addr_state": "CA",
        "application_type": "Individual",
        "loan_amnt": 10000.0,
        "funded_amnt": 10000.0,
        "int_rate": "10.00%",
        "installment": 322.67,
        "annual_inc": 80000.0,
        "annual_inc_joint": np.nan,
        "dti": 15.0,
        "dti_joint": np.nan,
        "fico_range_low": 720,
        "fico_range_high": 724,
        "delinq_2yrs": 0,
        "pub_rec": 0,
        "inq_last_6mths": 1,
        "loan_status": "Fully Paid",
        "total_rec_prncp": 10000.0,
        "recoveries": 0.0,
    }
    base.update(overrides)
    return base


class TestCleaningRules(unittest.TestCase):
    def test_missing_income_and_joint_coalesce_flagged_not_deleted(self) -> None:
        rows = [
            _make_loan_row(id="L1", annual_inc=np.nan),
            _make_loan_row(id="L2", annual_inc=0.0),
            _make_loan_row(id="L3", annual_inc=-1500.0),
            _make_loan_row(
                id="L4",
                application_type="Joint App",
                annual_inc=np.nan,
                annual_inc_joint=120000.0,
                dti=np.nan,
                dti_joint=14.0,
            ),
            _make_loan_row(id="L5", annual_inc=45000.0),
            _make_loan_row(id="L6", annual_inc=75000.0),
            _make_loan_row(id="L7", annual_inc=180000.0),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_csv = tmp_path / "raw.csv"
            clean_csv = tmp_path / "clean.csv"
            quarantine_csv = tmp_path / "quarantine.csv"
            report_md = tmp_path / "report.md"
            pd.DataFrame(rows).to_csv(raw_csv, index=False)

            out_df, _ = clean.run_cleaning_pipeline(
                input_path=raw_csv,
                clean_csv_path=clean_csv,
                quarantine_csv_path=quarantine_csv,
                report_md_path=report_md,
            )

            self.assertEqual(len(out_df), 7)
            by_id = out_df.set_index("loan_id")
            for lid in ("L1", "L2", "L3"):
                self.assertTrue(bool(by_id.loc[lid, "flag_missing_income"]))
                self.assertEqual(by_id.loc[lid, "income_band_code"], "MISSING_INVALID")
                self.assertEqual(by_id.loc[lid, "income_band_label"], "Missing / Invalid")

            self.assertFalse(bool(by_id.loc["L4", "flag_missing_income"]))
            self.assertEqual(by_id.loc["L4", "income_band_code"], "100K_150K")
            self.assertEqual(by_id.loc["L5", "income_band_label"], "$40k - <$70k")
            self.assertEqual(by_id.loc["L6", "income_band_label"], "$70k - <$100k")
            self.assertEqual(by_id.loc["L7", "income_band_label"], "$150k+")

    def test_extreme_loan_amounts_and_dti_flagged_not_deleted(self) -> None:
        rows = [
            _make_loan_row(id="N1", loan_amnt=10000, funded_amnt=10000, dti=12.0),
            _make_loan_row(id="N2", loan_amnt=11000, funded_amnt=11000, dti=15.0),
            _make_loan_row(id="N3", loan_amnt=12000, funded_amnt=12000, dti=18.0),
            _make_loan_row(id="N4", loan_amnt=10500, funded_amnt=10500, dti=14.0),
            _make_loan_row(id="N5", loan_amnt=11500, funded_amnt=11500, dti=16.0),
            _make_loan_row(id="EXT_AMT", loan_amnt=500000, funded_amnt=500000, dti=10.0),
            _make_loan_row(id="INV_AMT", loan_amnt=-500, funded_amnt=0, dti=10.0),
            _make_loan_row(id="EXT_DTI", loan_amnt=10000, funded_amnt=10000, dti=150.0),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_csv = tmp_path / "raw.csv"
            clean_csv = tmp_path / "clean.csv"
            quarantine_csv = tmp_path / "quarantine.csv"
            report_md = tmp_path / "report.md"
            pd.DataFrame(rows).to_csv(raw_csv, index=False)

            out_df, audit = clean.run_cleaning_pipeline(
                input_path=raw_csv,
                clean_csv_path=clean_csv,
                quarantine_csv_path=quarantine_csv,
                report_md_path=report_md,
            )

            self.assertEqual(len(out_df), 8)
            by_id = out_df.set_index("loan_id")
            self.assertTrue(bool(by_id.loc["EXT_AMT", "flag_outlier_loan_amount"]))
            self.assertTrue(bool(by_id.loc["INV_AMT", "flag_invalid_loan_amount"]))
            self.assertTrue(bool(by_id.loc["EXT_DTI", "flag_outlier_dti"]))
            self.assertTrue(bool(by_id.loc["EXT_AMT", "has_any_outlier_or_dq_flag"]))
            self.assertFalse(bool(by_id.loc["N1", "has_any_outlier_or_dq_flag"]))

            # Verify Flag Only audit steps keep rows_before == rows_after
            flag_steps = [a for a in audit if a.action_type == "Flag Only"]
            self.assertTrue(len(flag_steps) >= 2)
            for step in flag_steps:
                self.assertEqual(step.rows_before, step.rows_after)
                self.assertEqual(step.rows_delta, 0)

    def test_inconsistent_status_codes_and_quarantine(self) -> None:
        rows = [
            _make_loan_row(id="S1", loan_status="  fully   paid "),
            _make_loan_row(id="S2", loan_status="Charged Off"),
            _make_loan_row(id="S3", loan_status="default"),
            _make_loan_row(
                id="S4",
                loan_status="Does not meet the credit policy. Status: Fully Paid",
            ),
            _make_loan_row(
                id="S5",
                loan_status="does not meet the credit policy. status:charged off",
            ),
            _make_loan_row(id="S6", loan_status="Current"),
            _make_loan_row(id="S7", loan_status="Late (31-120 days)"),
            _make_loan_row(id="S8", loan_status="In Grace Period"),
            _make_loan_row(id="S9", loan_status="Issued"),
            _make_loan_row(id="Q1", loan_status="Mystery Status"),
            _make_loan_row(id="Q2", loan_status=np.nan),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_csv = tmp_path / "raw.csv"
            clean_csv = tmp_path / "clean.csv"
            quarantine_csv = tmp_path / "quarantine.csv"
            report_md = tmp_path / "report.md"
            pd.DataFrame(rows).to_csv(raw_csv, index=False)

            out_df, audit = clean.run_cleaning_pipeline(
                input_path=raw_csv,
                clean_csv_path=clean_csv,
                quarantine_csv_path=quarantine_csv,
                report_md_path=report_md,
            )

            self.assertEqual(len(out_df), 9)
            self.assertTrue(quarantine_csv.exists())
            q_df = pd.read_csv(quarantine_csv)
            self.assertEqual(set(q_df["loan_id"]), {"Q1", "Q2"})

            by_id = out_df.set_index("loan_id")
            self.assertEqual(int(by_id.loc["S1", "is_resolved"]), 1)
            self.assertEqual(int(by_id.loc["S1", "is_default"]), 0)
            self.assertEqual(int(by_id.loc["S1", "credit_policy_met"]), 1)

            self.assertEqual(int(by_id.loc["S2", "is_default"]), 1)
            self.assertEqual(int(by_id.loc["S3", "is_default"]), 1)

            self.assertEqual(int(by_id.loc["S4", "is_default"]), 0)
            self.assertEqual(int(by_id.loc["S4", "credit_policy_met"]), 0)
            self.assertEqual(int(by_id.loc["S5", "is_default"]), 1)
            self.assertEqual(int(by_id.loc["S5", "credit_policy_met"]), 0)

            for unresolved_id in ("S6", "S7", "S8", "S9"):
                self.assertEqual(int(by_id.loc[unresolved_id, "is_resolved"]), 0)
                self.assertTrue(pd.isna(by_id.loc[unresolved_id, "is_default"]))

            report_text = report_md.read_text(encoding="utf-8")
            self.assertIn("Rule-by-Rule Row Counts (Before & After)", report_text)
            quarantine_step = next(a for a in audit if a.action_type == "Quarantine")
            self.assertEqual(quarantine_step.rows_before, 11)
            self.assertEqual(quarantine_step.rows_after, 9)
            self.assertEqual(quarantine_step.rows_affected, 2)

    def test_footer_and_duplicate_removal(self) -> None:
        rows = [
            _make_loan_row(id="DUP1", loan_amnt=10000),
            _make_loan_row(id="DUP1", loan_amnt=20000),
            _make_loan_row(id="OK1", loan_amnt=15000),
            {
                **_make_loan_row(id="Total amount funded in policy code 1: 12345"),
                "loan_status": np.nan,
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_csv = tmp_path / "raw.csv"
            clean_csv = tmp_path / "clean.csv"
            quarantine_csv = tmp_path / "quarantine.csv"
            report_md = tmp_path / "report.md"
            pd.DataFrame(rows).to_csv(raw_csv, index=False)

            out_df, audit = clean.run_cleaning_pipeline(
                input_path=raw_csv,
                clean_csv_path=clean_csv,
                quarantine_csv_path=quarantine_csv,
                report_md_path=report_md,
            )

            self.assertEqual(list(out_df["loan_id"]), ["DUP1", "OK1"])
            self.assertEqual(float(out_df.set_index("loan_id").loc["DUP1", "loan_amount"]), 10000.0)
            footer_step = next(a for a in audit if "footer" in a.rule_name.lower())
            self.assertEqual((footer_step.rows_before, footer_step.rows_after), (4, 3))
            dup_step = next(a for a in audit if "deduplicate" in a.rule_name.lower())
            self.assertEqual((dup_step.rows_before, dup_step.rows_after), (3, 2))

    def test_parsers_lti_and_empty_csv_edge_cases(self) -> None:
        emp = clean.parse_emp_length(pd.Series(["< 1 year", "10+ years", "3 years", "n/a", None]))
        self.assertEqual(float(emp.iloc[0]), 0.5)
        self.assertEqual(float(emp.iloc[1]), 10.0)
        self.assertEqual(float(emp.iloc[2]), 3.0)
        self.assertTrue(pd.isna(emp.iloc[3]))
        self.assertTrue(pd.isna(emp.iloc[4]))

        rates = clean.parse_int_rate_decimal(pd.Series(["12.50%", 15.0, 0.085, "bad", None]))
        self.assertAlmostEqual(float(rates.iloc[0]), 0.125, places=6)
        self.assertAlmostEqual(float(rates.iloc[1]), 0.15, places=6)
        self.assertAlmostEqual(float(rates.iloc[2]), 0.085, places=6)
        self.assertTrue(pd.isna(rates.iloc[3]))
        self.assertTrue(pd.isna(rates.iloc[4]))

        dates = clean.parse_issue_date(pd.Series(["Dec-2015", "2016-03-15", "not-a-date"]))
        self.assertEqual(dates.iloc[0], pd.Timestamp("2015-12-01"))
        self.assertEqual(dates.iloc[1], pd.Timestamp("2016-03-01"))
        self.assertTrue(pd.isna(dates.iloc[2]))

        # Empty CSV (headers only) should succeed with 0 rows and no crash
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_csv = tmp_path / "empty.csv"
            pd.DataFrame(columns=list(_make_loan_row().keys())).to_csv(raw_csv, index=False)
            out_df, _ = clean.run_cleaning_pipeline(
                raw_csv,
                tmp_path / "clean.csv",
                tmp_path / "quarantine.csv",
                tmp_path / "report.md",
            )
            self.assertEqual(len(out_df), 0)
            self.assertFalse((tmp_path / "quarantine.csv").exists())

    def test_discover_raw_dataset_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / ".gitkeep").touch()
            with self.assertRaises(FileNotFoundError):
                clean.discover_raw_dataset(tmp_path)

            (tmp_path / "a.csv").write_text("id\n1\n", encoding="utf-8")
            (tmp_path / "b.csv.gz").write_text("placeholder", encoding="utf-8")
            with self.assertRaises(ValueError):
                clean.discover_raw_dataset(tmp_path)


class TestRiskBands(unittest.TestCase):
    def _classify(self, **overrides: object) -> str:
        row = {
            "grade": "A",
            "term_months": 36,
            "dti": 15.0,
            "fico_orig_low": 720,
            "delinq_2yrs": 0,
            "pub_rec": 0,
            "inq_last_6mths": 1,
        }
        row.update(overrides)
        return str(clean.assign_risk_band(pd.DataFrame([row])).iloc[0])

    def test_high_risk_rules(self) -> None:
        self.assertEqual(self._classify(grade=None), "High")
        self.assertEqual(self._classify(grade="H"), "High")
        self.assertEqual(self._classify(fico_orig_low=np.nan), "High")
        self.assertEqual(self._classify(grade="E"), "High")
        self.assertEqual(self._classify(grade="F"), "High")
        self.assertEqual(self._classify(grade="G"), "High")
        self.assertEqual(self._classify(grade="D", term_months=60), "High")
        self.assertEqual(self._classify(grade="D", dti=25.0), "High")
        self.assertEqual(self._classify(grade="D", dti=np.nan), "High")
        self.assertEqual(self._classify(grade="D", fico_orig_low=675), "High")
        self.assertEqual(self._classify(grade="A", fico_orig_low=655), "High")
        self.assertEqual(self._classify(grade="A", dti=35.0), "High")
        self.assertEqual(self._classify(grade="C", dti=np.nan), "High")
        self.assertEqual(self._classify(grade="C", delinq_2yrs=2), "High")
        self.assertEqual(self._classify(grade="C", pub_rec=1), "High")

    def test_medium_risk_rules(self) -> None:
        self.assertEqual(self._classify(grade="C"), "Medium")
        self.assertEqual(
            self._classify(grade="D", term_months=36, dti=20.0, fico_orig_low=700),
            "Medium",
        )
        self.assertEqual(self._classify(grade="B", term_months=60), "Medium")
        self.assertEqual(self._classify(grade="B", dti=20.0), "Medium")
        self.assertEqual(self._classify(grade="B", dti=np.nan), "Medium")
        self.assertEqual(self._classify(grade="B", fico_orig_low=695), "Medium")
        self.assertEqual(self._classify(grade="B", delinq_2yrs=1), "Medium")
        self.assertEqual(self._classify(grade="A", fico_orig_low=680), "Medium")
        self.assertEqual(self._classify(grade="A", dti=25.0), "Medium")
        self.assertEqual(self._classify(grade="A", delinq_2yrs=1), "Medium")
        self.assertEqual(self._classify(grade="A", inq_last_6mths=3), "Medium")
        self.assertEqual(self._classify(grade="A", pub_rec=1), "Medium")

    def test_low_risk_rules_and_boundaries(self) -> None:
        self.assertEqual(
            self._classify(
                grade="A",
                term_months=60,
                dti=19.99,
                fico_orig_low=700,
                delinq_2yrs=0,
                pub_rec=0,
                inq_last_6mths=2,
            ),
            "Low",
        )
        self.assertEqual(
            self._classify(
                grade="B",
                term_months=36,
                dti=19.99,
                fico_orig_low=700,
                delinq_2yrs=0,
                pub_rec=0,
                inq_last_6mths=2,
            ),
            "Low",
        )

    def test_origination_only_no_post_origination_leakage(self) -> None:
        row_a = _make_loan_row(
            id="LEAK1",
            grade="A",
            loan_status="Fully Paid",
            total_rec_prncp=10000.0,
            recoveries=0.0,
        )
        row_b = _make_loan_row(
            id="LEAK1",
            grade="A",
            loan_status="Charged Off",
            total_rec_prncp=100.0,
            recoveries=50.0,
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            p1, p2 = tmp_path / "r1.csv", tmp_path / "r2.csv"
            pd.DataFrame([row_a]).to_csv(p1, index=False)
            pd.DataFrame([row_b]).to_csv(p2, index=False)

            out1, _ = clean.run_cleaning_pipeline(
                p1, tmp_path / "c1.csv", tmp_path / "q1.csv", tmp_path / "m1.md"
            )
            out2, _ = clean.run_cleaning_pipeline(
                p2, tmp_path / "c2.csv", tmp_path / "q2.csv", tmp_path / "m2.md"
            )
            self.assertEqual(out1.iloc[0]["risk_band"], out2.iloc[0]["risk_band"])
            self.assertEqual(out1.iloc[0]["income_band_code"], out2.iloc[0]["income_band_code"])


class TestKPIFormulas(unittest.TestCase):
    def test_portfolio_kpis_exclude_unresolved_from_default_and_loss(self) -> None:
        df = pd.DataFrame(
            [
                # Resolved Non-Default: funded 10,000, rate 0.10, repaid 10,000, loss 0
                {
                    "grade": "A",
                    "funded_amount": 10000.0,
                    "int_rate": 0.10,
                    "is_resolved": 1,
                    "is_default": 0,
                    "recoveries": 0.0,
                    "net_principal_loss": 0.0,
                },
                # Resolved Default: funded 20,000, rate 0.25, repaid 5,000, rec 1,000 -> loss 14,000
                {
                    "grade": "D",
                    "funded_amount": 20000.0,
                    "int_rate": 0.25,
                    "is_resolved": 1,
                    "is_default": 1,
                    "recoveries": 1000.0,
                    "net_principal_loss": 14000.0,
                },
                # Unresolved loan: must count only in total_loans / unresolved_loans
                {
                    "grade": "B",
                    "funded_amount": 50000.0,
                    "int_rate": 0.15,
                    "is_resolved": 0,
                    "is_default": pd.NA,
                    "recoveries": 0.0,
                    "net_principal_loss": np.nan,
                },
            ]
        )

        m = kpis.compute_portfolio_kpis(df)
        self.assertEqual(m["total_loans"], 3)
        self.assertEqual(m["resolved_loans"], 2)
        self.assertEqual(m["unresolved_loans"], 1)
        self.assertAlmostEqual(float(m["unresolved_share"]), 1 / 3, places=6)
        self.assertAlmostEqual(float(m["total_funded"]), 30000.0, places=2)
        self.assertAlmostEqual(float(m["avg_loan_size"]), 15000.0, places=2)
        self.assertEqual(m["default_count"], 1)
        self.assertAlmostEqual(float(m["default_rate_count"]), 0.5, places=6)
        self.assertAlmostEqual(float(m["defaulted_principal"]), 20000.0, places=2)
        self.assertAlmostEqual(float(m["default_rate_dollar"]), 20000.0 / 30000.0, places=6)
        # Weighted int rate = (10000*0.10 + 20000*0.25) / 30000 = 6000 / 30000 = 0.20
        self.assertAlmostEqual(float(m["weighted_avg_int_rate"]), 0.20, places=6)
        self.assertAlmostEqual(float(m["total_net_principal_loss"]), 14000.0, places=2)
        self.assertAlmostEqual(float(m["net_loss_rate"]), 14000.0 / 30000.0, places=6)
        self.assertAlmostEqual(float(m["loss_severity"]), 14000.0 / 20000.0, places=6)
        self.assertAlmostEqual(float(m["recovery_rate"]), 1000.0 / 20000.0, places=6)

    def test_zero_resolved_loans_returns_none_safely(self) -> None:
        df = pd.DataFrame(
            [
                {
                    "grade": "A",
                    "funded_amount": 10000.0,
                    "int_rate": 0.12,
                    "is_resolved": 0,
                    "is_default": pd.NA,
                    "recoveries": 0.0,
                    "net_principal_loss": np.nan,
                }
            ]
        )
        m = kpis.compute_portfolio_kpis(df)
        self.assertEqual(m["total_loans"], 1)
        self.assertEqual(m["resolved_loans"], 0)
        self.assertEqual(m["unresolved_share"], 1.0)
        self.assertIsNone(m["default_rate_count"])
        self.assertIsNone(m["net_loss_rate"])

    def test_compute_kpis_by_group_and_python_reconciliation_aggs(self) -> None:
        df = pd.DataFrame(
            [
                {
                    "loan_id": "1",
                    "grade": "A",
                    "purpose": "credit_card",
                    "income_band_code": "70K_100K",
                    "funded_amount": 10000.0,
                    "int_rate": 0.10,
                    "is_resolved": 1,
                    "is_default": 0,
                    "recoveries": 0.0,
                    "net_principal_loss": 0.0,
                },
                {
                    "loan_id": "2",
                    "grade": None,
                    "purpose": None,
                    "income_band_code": None,
                    "funded_amount": 20000.0,
                    "int_rate": 0.20,
                    "is_resolved": 1,
                    "is_default": 1,
                    "recoveries": 0.0,
                    "net_principal_loss": 20000.0,
                },
                {
                    "loan_id": "3",
                    "grade": "A",
                    "purpose": "credit_card",
                    "income_band_code": "70K_100K",
                    "funded_amount": 15000.0,
                    "int_rate": 0.12,
                    "is_resolved": 0,
                    "is_default": pd.NA,
                    "recoveries": 0.0,
                    "net_principal_loss": np.nan,
                },
            ]
        )
        by_grade = kpis.compute_kpis_by_group(df, "grade").set_index("grade")
        self.assertEqual(int(by_grade.loc["A", "total_loans"]), 2)
        self.assertEqual(int(by_grade.loc["A", "resolved_loans"]), 1)
        self.assertAlmostEqual(float(by_grade.loc["A", "default_rate_count"]), 0.0, places=6)
        self.assertEqual(int(by_grade.loc["UNKNOWN", "default_count"]), 1)

        aggs = reconcile_oracle.compute_python_aggregates(df)
        self.assertEqual(int(aggs["summary"].iloc[0]["resolved_loan_count"]), 2)
        self.assertEqual(set(aggs["grade"]["grade"]), {"A", "UNKNOWN"})
        self.assertEqual(set(aggs["purpose_code"]["purpose_code"]), {"credit_card", "unknown"})
        self.assertEqual(set(aggs["income_band_code"]["income_band_code"]), {"70K_100K", "MISSING_INVALID"})


class TestReconciliation(unittest.TestCase):
    def test_reconcile_identifies_match_rounding_and_mismatch(self) -> None:
        py_df = pd.DataFrame(
            [
                {"grade": "A", "loan_count": 10, "default_count": 1, "default_rate": 0.1000000},
                {"grade": "B", "loan_count": 3, "default_count": 1, "default_rate": 1 / 3},
                {"grade": "C", "loan_count": 5, "default_count": 2, "default_rate": 0.4},
                {"grade": "UNKNOWN", "loan_count": 2, "default_count": 0, "default_rate": 0.0},
            ]
        )
        ora_df = pd.DataFrame(
            [
                {"grade": "A", "loan_count": 10, "default_count": 1, "default_rate": 0.1000000},
                {"grade": "B", "loan_count": 3, "default_count": 1, "default_rate": 0.333333},
                {"grade": "C", "loan_count": 6, "default_count": 2, "default_rate": 2 / 6},
            ]
        )
        spec = reconcile_oracle.DIMENSIONS[0]
        res = reconcile_oracle.reconcile_dimension(py_df, ora_df, spec).set_index("grade")

        self.assertEqual(res.loc["A", "status"], "MATCH")
        self.assertEqual(res.loc["B", "status"], "ROUNDING_ONLY")
        self.assertEqual(res.loc["C", "status"], "MISMATCH")
        self.assertIn("loan_count differs while default_count matches", res.loc["C", "mismatch_cause"])
        self.assertEqual(res.loc["UNKNOWN", "status"], "MISMATCH")
        self.assertIn("UNKNOWN", res.loc["UNKNOWN", "mismatch_cause"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
