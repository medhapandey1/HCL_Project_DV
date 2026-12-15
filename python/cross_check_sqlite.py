"""Cross-check default counts: pandas vs SQL (SQLite stand-in, NOT Oracle)."""
import sqlite3
from pathlib import Path
import pandas as pd
ROOT = Path(__file__).resolve().parent.parent
d = pd.read_csv(ROOT / "data/clean/loans_clean.csv", low_memory=False)
db = sqlite3.connect(":memory:")
d.to_sql("loans", db, index=False)
lines = ["# Default count cross-check: pandas vs SQLite", "",
         "SQLite is used as a stand-in. Oracle reconciliation has not been run.", "",
         "| Group | Value | pandas | SQL | Match |", "| :--- | :--- | ---: | ---: | :---: |"]
for col in ["grade", "income_band_label", "purpose"]:
    py = d[d.is_resolved == 1].groupby(col).is_default.sum()
    sql = dict(db.execute(f"SELECT {col}, SUM(UPPER(loan_status_raw) IN ('CHARGED OFF','DEFAULT')) "
                          f"FROM loans WHERE UPPER(loan_status_raw) IN ('CHARGED OFF','DEFAULT','FULLY PAID') GROUP BY {col}"))
    for k, v in py.items():
        lines.append(f"| {col} | {k} | {int(v)} | {sql[k]} | {'Yes' if int(v) == sql[k] else 'NO'} |")
(ROOT / "docs/cross_check.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("mismatches:", sum(l.endswith("| NO |") for l in lines))
