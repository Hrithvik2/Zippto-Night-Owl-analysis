# Zippto Night Owl

Zippto launched midnight-to-4 AM delivery in 4 cities 8 weeks ago and waived the delivery fee for a random half of users. The CFO thinks nights burn cash. Growth says they build a habit. This repo settles it with data.

**Answer in one paragraph.** As run, nights lose ₹21.52 per order (about ₹79,000 a week) while a day order earns ₹97.17. The loss is a store-density problem concentrated in Gurugram and Hyderabad. Free delivery lifted night orders 14.9% over 8 weeks, but the lift decayed from +37% in week 1 to 0% in week 8, it added no new night customers, and it lowered total margin per user by 2%. Night users do not order more in the day. Recommendation: keep nights, end the fee waiver, and halve the night store footprint in the two weak cities as a 4-week test.

## Deliverables

| Requirement | Where |
|---|---|
| Report (PDF: CFO memo, report, answer table) | [reports/Zippto_Night_Owl_Report.pdf](reports/Zippto_Night_Owl_Report.pdf) |
| M1 Data quality | [report §1](reports/report.md#1-data-quality-m1), [sql/01_clean.sql](sql/01_clean.sql), [sql/02_dq_log.sql](sql/02_dq_log.sql), [outputs/dq_log.csv](outputs/dq_log.csv) |
| M2 Unit economics | [report §2](reports/report.md#2-unit-economics-m2), [src/unit_economics.py](src/unit_economics.py) |
| M3 The 12 questions, with queries | [reports/answers.md](reports/answers.md), [sql/03_answers.sql](sql/03_answers.sql) |
| M4 Experiment readout | [report §3](reports/report.md#3-experiment-readout-m4), [src/experiment.py](src/experiment.py) |
| M5 Dashboard (Streamlit) | [app/dashboard.py](app/dashboard.py). [Live link](https://zippto-night-owl-analysis-9ivvsfbrsditb4rsbvpuz9.streamlit.app/) |
| M6 CFO memo (1 page) | [reports/cfo_memo.md](reports/cfo_memo.md) (page 1 of the PDF) |
| M7 AI judgment | [report §5](reports/report.md#5-ai-judgment-m7) |
| Bonus: night users in the day, 4-week forecast, ask-the-data | [report §4](reports/report.md#4-bonus), [src/bonus.py](src/bonus.py), dashboard tabs "Forecast" and "Ask the data" |

## The 12 answers

| # | Question | Answer |
|---|---|---|
| 1 | Delivered orders after cleaning | **316,981** |
| 2 | Net GMV by city since launch | Bengaluru ₹3,21,23,771.74 > Mumbai ₹2,91,64,027.49 > Gurugram ₹1,70,17,372.66 > Hyderabad ₹1,68,15,852.52 |
| 3 | Night share of orders since launch | **16.89%** (29,343 of 173,726) |
| 4 | AOV since launch | Night **₹475.08**, day **₹575.30** |
| 5 | On-time % since launch | Night **80.31%**, day **66.58%** |
| 6 | Contribution margin per order since launch | Night **−₹21.52**, day **+₹97.17** |
| 7 | City with the most negative margin per night order | **Hyderabad** (−₹52.14); Gurugram −₹50.65, Mumbai −₹9.41, Bengaluru −₹1.77 |
| 8 | Night repeat rate | **85.72%** (7,687 of 8,968) |
| 9 | Refund rate since launch | Night **2.72%**, day **1.81%** |
| 10 | Duplicate order rows removed | **3,702** |
| 11 | Raw rows stamped in UTC | **102,224** |
| 12 | Night orders per assigned user | Free delivery **0.7467**, control **0.6501**, lift **+14.85%** |

Queries and full result tables: [reports/answers.md](reports/answers.md).

## Run it

Works on Windows, macOS and Linux with Python 3.9+. On macOS/Linux type `python3` instead of `python`.

```bash
python run.py setup
```

```bash
python run.py dashboard
```

```bash
python run.py all
```

`setup` creates `.venv` and installs the packages. `dashboard` serves the site at http://localhost:8501 (`python run.py stop` stops it). `all` unzips the dataset, builds the clean tables, writes the 12 answers, runs the analyses, builds the figures and PDF, and runs the tests, in under a minute. Step-by-step instructions, including pushing to GitHub and deploying, are in [GUIDE.md](GUIDE.md) ([PDF](GUIDE.pdf)).

## How it is built

```
data/zippto_night_owl_v1.1.zip   the dataset as provided
sql/01_clean.sql                 raw -> clean, one staged table per cleaning step
sql/02_dq_log.sql                issue / rows affected / before / after ledger
sql/03_answers.sql               one query per business question
src/pipeline.py                  runs the SQL in DuckDB, writes parquet + answers.md
src/unit_economics.py            margin ladder by hour band and city, scenarios
src/experiment.py                randomisation, effects with CIs, novelty
src/bonus.py                     night users' day behaviour, forecast + backtest
src/figures.py, build_report.py  figures and the PDF
app/dashboard.py, app/ask.py     Streamlit dashboard and question-to-SQL rules
tests/test_pipeline.py           independent pandas re-computation + invariants
run.py                           cross-platform runner (setup / dashboard / stop / all / test)
data/clean/, outputs/            generated; committed so the dashboard deploys as-is
```

Design choices:

- **SQL for anything that is an answer.** Each of the 12 numbers is one readable query on the clean tables.
- **Cleaning is staged** (`stg_typed → stg_dedup → stg_no_test → orders_clean`), so the before/after counts are computed from the tables, not asserted.
- **Raw CSV is loaded as text.** Type inference on the mixed UTC/IST column fails silently.
- **Night store cost comes from a calendar grid** of store-nights, not from orders, so empty store-nights would still be charged.
- **Experiment statistics are per customer** (the unit of randomisation); order-level ratios use a customer bootstrap.
- **Tests recompute the answers a second way** in pandas, sharing no code with the SQL.

## Deploy the dashboard (live link)

1. Push this repo to a public GitHub repository.
2. On [share.streamlit.io](https://share.streamlit.io), choose **New app**, pick the repo, set the main file to `app/dashboard.py`, and deploy.
3. Paste the URL into the table above.

The app reads only the committed files in `data/clean/` and `outputs/`; it needs no secrets.

## Walkthrough notes

- **A cleaning decision:** de-duplicate after normalising timestamps and cities, not before (1,133 vs 3,702 duplicates); and attribute refunds to the order, not the refund timestamp. Report §1.
- **How margin was computed:** report §2, `orders_clean` in [sql/01_clean.sql](sql/01_clean.sql) and Q6 in [sql/03_answers.sql](sql/03_answers.sql).
- **Could the experiment result be wrong:** report §3.4.
