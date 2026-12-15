# Test results

```
test_discover_raw_dataset_errors (test_pipeline.TestCleaningRules.test_discover_raw_dataset_errors) ... ok
test_extreme_loan_amounts_and_dti_flagged_not_deleted (test_pipeline.TestCleaningRules.test_extreme_loan_amounts_and_dti_flagged_not_deleted) ... ok
test_footer_and_duplicate_removal (test_pipeline.TestCleaningRules.test_footer_and_duplicate_removal) ... ok
test_inconsistent_status_codes_and_quarantine (test_pipeline.TestCleaningRules.test_inconsistent_status_codes_and_quarantine) ... ok
test_missing_income_and_joint_coalesce_flagged_not_deleted (test_pipeline.TestCleaningRules.test_missing_income_and_joint_coalesce_flagged_not_deleted) ... ok
test_parsers_lti_and_empty_csv_edge_cases (test_pipeline.TestCleaningRules.test_parsers_lti_and_empty_csv_edge_cases) ... ok
test_compute_kpis_by_group_and_python_reconciliation_aggs (test_pipeline.TestKPIFormulas.test_compute_kpis_by_group_and_python_reconciliation_aggs) ... ok
test_portfolio_kpis_exclude_unresolved_from_default_and_loss (test_pipeline.TestKPIFormulas.test_portfolio_kpis_exclude_unresolved_from_default_and_loss) ... ok
test_zero_resolved_loans_returns_none_safely (test_pipeline.TestKPIFormulas.test_zero_resolved_loans_returns_none_safely) ... ok
test_reconcile_identifies_match_rounding_and_mismatch (test_pipeline.TestReconciliation.test_reconcile_identifies_match_rounding_and_mismatch) ... ok
test_high_risk_rules (test_pipeline.TestRiskBands.test_high_risk_rules) ... ok
test_low_risk_rules_and_boundaries (test_pipeline.TestRiskBands.test_low_risk_rules_and_boundaries) ... ok
test_medium_risk_rules (test_pipeline.TestRiskBands.test_medium_risk_rules) ... ok
test_origination_only_no_post_origination_leakage (test_pipeline.TestRiskBands.test_origination_only_no_post_origination_leakage) ... ok

----------------------------------------------------------------------
Ran 14 tests in 0.320s

OK
```
