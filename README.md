# Loan Default Analysis and Risk Dashboard

Medha Pandey, Roll No 2500320100710

Real LendingClub loans (2007-2011, 39,717 rows; public copy from github.com/slkanthi/LendingClubCaseStudy) in `data/raw/loan.csv.gz`.

## Run
    pip install -r python/requirements.txt
    python -m unittest discover -s python/tests -v
    python python/clean.py
    cd python
    python make_outputs.py
    python cross_check_sqlite.py
Open `dashboard.html` in a browser.

## Results
Default rate 14.59% on 38,577 completed loans. Low 7.1%, Medium 15.0%, High 27.4%. See `docs/`.

## Status
- Done: cleaning, data quality report, KPIs, charts, HTML dashboard with 3 drill-downs, 14 passing tests, report.
- Not done: Oracle scripts not run; Power BI `.pbix` not built (see `powerbi/build_guide.md`); Oracle reconciliation, demo video and GitHub upload.

AI tools (Claude, Antigravity) helped with this project.
