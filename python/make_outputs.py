"""Create charts and an offline HTML dashboard from data/clean/loans_clean.csv."""
import json
from pathlib import Path
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import kpis

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "docs/screenshots"
d = pd.read_csv(ROOT / "data/clean/loans_clean.csv", low_memory=False)
BANDS = ["Under $40k", "$40k - <$70k", "$70k - <$100k", "$100k - <$150k", "$150k+"]

for col, title, order in [("risk_band", "risk band", ["Low", "Medium", "High"]), ("grade", "grade", list("ABCDEFG")),
                          ("income_band_label", "income band", BANDS), ("purpose", "purpose", None)]:
    t = kpis.compute_kpis_by_group(d, col).set_index(col)
    s = t.default_rate_count * 100
    s = s.reindex(order) if order else s.sort_values()
    fig, ax = plt.subplots(figsize=(8, 5 if col == "purpose" else 3.8))
    if col == "purpose":
        bars = ax.barh(s.index, s.values, color=["#ec407a", "#26c6da"]); ax.set_xlabel("Default rate (%)")
    else:
        bars = ax.bar(s.index.str.replace("$", r"\$"), s.values, color=["#ec407a", "#26c6da"]); ax.set_ylabel("Default rate (%)")
    ax.bar_label(bars, fmt="%.1f%%", fontsize=8); ax.set_title(f"Default rate by {title} (LendingClub 2007-2011)")
    plt.tight_layout(); plt.savefig(SHOTS / f"default_rate_by_{col}.png", dpi=160); plt.close()

r = d[d.is_resolved == 1].copy()
rows = [[str(x.loan_id), str(x.issue_date)[:4], int(x.term_months), x.grade, x.sub_grade, x.income_band_label,
         x.purpose, x.risk_band, int(x.funded_amount), int(x.is_default), round(x.net_principal_loss)]
        for x in r.itertuples()]
html = (ROOT / "python/dashboard_template.html").read_text(encoding="utf-8")
(ROOT / "dashboard.html").write_text(html.replace("__DATA__", json.dumps(rows, separators=(",", ":"))), encoding="utf-8")
print("charts and dashboard.html written")
