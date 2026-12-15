"""
Portfolio and segment KPI calculations implementing docs/problem_and_kpis.md.

All default-rate and loss KPIs operate strictly on resolved loans
(is_resolved == 1 and is_default in {0, 1}), while total/unresolved counts
capture censoring coverage (unresolved_share).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def compute_portfolio_kpis(df: pd.DataFrame) -> dict[str, float | int | None]:
    """Compute portfolio-level volume, coverage, default, and loss KPIs."""
    work = df.copy()
    is_resolved_s = pd.to_numeric(work["is_resolved"], errors="coerce").fillna(0).astype(int)
    is_default_s = pd.to_numeric(work["is_default"], errors="coerce")

    resolved_mask = (is_resolved_s == 1) & (is_default_s.isin([0, 1]))
    resolved = work.loc[resolved_mask].copy()

    n_total = int(len(work))
    n_resolved = int(len(resolved))
    n_unresolved = int((is_resolved_s == 0).sum())
    unresolved_share = (n_unresolved / n_total) if n_total > 0 else None

    if n_resolved == 0:
        return {
            "total_loans": n_total,
            "resolved_loans": 0,
            "unresolved_loans": n_unresolved,
            "unresolved_share": unresolved_share,
            "total_funded": 0.0,
            "avg_loan_size": None,
            "default_count": 0,
            "default_rate_count": None,
            "defaulted_principal": 0.0,
            "default_rate_dollar": None,
            "weighted_avg_int_rate": None,
            "total_net_principal_loss": 0.0,
            "net_loss_rate": None,
            "loss_severity": None,
            "recovery_rate": None,
        }

    funded = pd.to_numeric(resolved["funded_amount"], errors="coerce").fillna(0.0).astype(float)
    int_rate = pd.to_numeric(resolved["int_rate"], errors="coerce").fillna(0.0).astype(float)
    net_loss = pd.to_numeric(resolved["net_principal_loss"], errors="coerce").fillna(0.0).astype(float)
    recoveries = pd.to_numeric(resolved["recoveries"], errors="coerce").fillna(0.0).astype(float)
    default_flag = is_default_s.loc[resolved_mask].astype(int) == 1

    total_funded = float(funded.sum())
    default_count = int(default_flag.sum())
    defaulted_principal = float(funded.loc[default_flag].sum())
    total_net_loss = float(net_loss.sum())
    default_net_loss = float(net_loss.loc[default_flag].sum())
    default_recoveries = float(recoveries.loc[default_flag].sum())

    return {
        "total_loans": n_total,
        "resolved_loans": n_resolved,
        "unresolved_loans": n_unresolved,
        "unresolved_share": unresolved_share,
        "total_funded": total_funded,
        "avg_loan_size": total_funded / n_resolved,
        "default_count": default_count,
        "default_rate_count": default_count / n_resolved,
        "defaulted_principal": defaulted_principal,
        "default_rate_dollar": (defaulted_principal / total_funded) if total_funded > 0 else None,
        "weighted_avg_int_rate": (
            float((funded * int_rate).sum()) / total_funded if total_funded > 0 else None
        ),
        "total_net_principal_loss": total_net_loss,
        "net_loss_rate": (total_net_loss / total_funded) if total_funded > 0 else None,
        "loss_severity": (
            default_net_loss / defaulted_principal if defaulted_principal > 0 else None
        ),
        "recovery_rate": (
            default_recoveries / defaulted_principal if defaulted_principal > 0 else None
        ),
    }


def compute_kpis_by_group(df: pd.DataFrame, group_col: str) -> pd.DataFrame:
    """Compute resolved-loan KPIs grouped by a single dimension column."""
    rows: list[dict[str, object]] = []
    grouped_series = df[group_col].fillna("UNKNOWN").astype(str)
    for key, idx in df.groupby(grouped_series, sort=True).groups.items():
        metrics = compute_portfolio_kpis(df.loc[idx])
        rows.append({group_col: key, **metrics})
    return pd.DataFrame(rows)
