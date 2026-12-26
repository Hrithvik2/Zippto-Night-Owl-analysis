# Project guide: run it, push it, deploy it

A short handover for anyone picking up this project. For the findings, read [README.md](README.md) and [reports/report.md](reports/report.md).

## 1. What this project is

Zippto (a 10-minute grocery app) launched midnight-to-4 AM delivery and gave free delivery to a random half of users. This project answers one question with data: **do night orders burn cash or build a habit?**

## 2. What it does

| Step | What happens | Code | Result |
|---|---|---|---|
| 1. Clean | Fixes UTC/IST timestamps, city spellings, duplicates, test orders, refund rows | `sql/01_clean.sql`, `sql/02_dq_log.sql` | `data/clean/*.parquet`, `outputs/dq_log.csv` |
| 2. Answer | Runs one SQL query per business question (12 in total) | `sql/03_answers.sql` | `reports/answers.md` |
| 3. Unit economics | Margin per order by hour band and city, plus scenarios | `src/unit_economics.py` | `outputs/ue_*.csv` |
| 4. Experiment | Free delivery vs control: randomisation check, effects, confidence intervals, novelty | `src/experiment.py` | `outputs/exp_*.csv` |
| 5. Bonus | Night users' day behaviour, 4-week forecast | `src/bonus.py` | `outputs/bonus_*.csv` |
| 6. Report | Figures and one PDF (CFO memo + report + answer table) | `src/figures.py`, `src/build_report.py` | `reports/Zippto_Night_Owl_Report.pdf` |
| 7. Tests | Recomputes the answers a second way and checks they match | `tests/test_pipeline.py` | 13 tests |
| 8. Dashboard | Interactive website with filters, drill-down and "ask the data" | `app/dashboard.py`, `app/ask.py` | runs in the browser |

`src/pipeline.py` drives steps 1 and 2. Everything runs in DuckDB (an in-process database, nothing to install separately).

## 3. How it was built, in short

1. Profiled the raw data to find the problems before writing any cleaning code.
2. Wrote the cleaning as staged SQL tables, so every before/after count is computed, not typed in.
3. Wrote the 12 answers as plain SQL on the clean tables.
4. Added the analyses in Python on top of the clean tables.
5. Built the dashboard on the same clean tables, so its numbers match the report.
6. Wrote tests that recompute the answers independently in pandas.
7. Wrote the report and the one-page CFO memo from the outputs.

## 4. Run it on your computer (Windows, macOS or Linux)

Every step is the same command on every system, through one script: `run.py`.

### 4.1 Install the two tools you need (once per computer)

| Tool | Windows | macOS |
|---|---|---|
| **Python 3.9 or newer** | Download from https://www.python.org/downloads/ and run the installer. **Tick "Add python.exe to PATH"** on the first screen. | Already installed on most Macs. If `python3 --version` fails, install from https://www.python.org/downloads/ |
| **Git** (only needed for section 5) | Download from https://git-scm.com/download/win and accept the defaults. | Run `git --version`; macOS offers to install it if missing. |

### 4.2 Open a terminal in the project folder

- **Windows:** extract the zip (right-click, **Extract All**). Open the extracted `zippto-night-owl` folder in File Explorer, click the address bar, type `powershell` and press Enter.
- **macOS:** extract the zip (double-click). Open the **Terminal** app, type `cd ` (with a space), drag the `zippto-night-owl` folder into the window and press Enter.

To check you are in the right place, the folder listing (`dir` on Windows, `ls` on macOS) should show `run.py` and `GUIDE.md`.

### 4.3 The commands

On **Windows** type `python`. On **macOS/Linux** type `python3`. Everything after that word is identical.

| What you want | Windows | macOS / Linux |
|---|---|---|
| Install packages (first time only, needs internet, 1 to 3 minutes) | `python run.py setup` | `python3 run.py setup` |
| Start the dashboard website | `python run.py dashboard` | `python3 run.py dashboard` |
| Stop the dashboard | `Ctrl+C` in that window, or `python run.py stop` from another | `Ctrl+C`, or `python3 run.py stop` |
| Rebuild data, answers, PDF and run the tests | `python run.py all` | `python3 run.py all` |
| Run the tests only | `python run.py test` | `python3 run.py test` |

So a first run on Windows is:

```bash
python run.py setup
```

```bash
python run.py dashboard
```

The dashboard opens in your browser at http://localhost:8501. If it does not open by itself, type that address into the browser.

### 4.4 Stop the dashboard

Click the terminal window where it is running and press `Ctrl+C`. If that window is closed, open a terminal in the project folder (4.2) and run `python run.py stop` (Windows) or `python3 run.py stop` (macOS). Stopping deletes nothing; start it again with the dashboard command.

### 4.5 Good to know

- The dashboard works straight after `setup`, because the cleaned data in `data/clean/` and `outputs/` is already in the project. `all` is only needed if you change the SQL or Python.
- The project does not ship the installed packages (`.venv`). A Python environment only works on the computer and folder it was created on, so `setup` builds a fresh one. `requirements-lock.txt` lists the exact versions this was built and tested with.
- The PDF step uses Google Chrome, or Microsoft Edge on Windows. Without either it still writes `reports/Zippto_Night_Owl_Report.html`, which you can print to PDF from any browser.
- macOS and Linux users who prefer `make` can use `make setup`, `make all`, `make dashboard`; they do the same thing.
- This project was built and tested on macOS. The Windows steps use only standard Python and have not been run on a Windows machine; if one fails, section 8 lists the usual causes.

## 5. Push it to GitHub

If you received this project as a zip, first turn the folder into a git repository with `git init -b main` (skip this if the folder already has a `.git` directory).

1. On github.com, click **New repository**. Give it a name, set it to **Public**, and do **not** tick "Add a README" (the project already has one).
2. In a terminal opened in the project folder (section 4.2), commit the files. These git commands are the same on Windows and macOS:

```bash
git add .
```

```bash
git commit -m "Zippto Night Owl analysis"
```

3. Connect the folder to your GitHub repository. Replace `YOUR-USERNAME` and `YOUR-REPO` with your own:

```bash
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPO.git
```

```bash
git push -u origin main
```

The first `git push` opens a browser window asking you to sign in to GitHub; sign in and it continues.

If git asks who you are on the first commit, set your name and email once with `git config --global user.name "Your Name"` and `git config --global user.email "you@example.com"`, then commit again.

Later changes are three commands: `git add .`, `git commit -m "what changed"`, `git push`.

What is and is not uploaded (controlled by [.gitignore](.gitignore)):

- Uploaded: code, SQL, reports, the dataset zip (9 MB), cleaned data (14 MB), outputs.
- Not uploaded: `.venv/` (the installed packages) and `data/raw/` (re-created from the zip by the pipeline).

## 6. Deploy the dashboard (the live link)

This uses Streamlit Community Cloud, which is free and reads directly from your public GitHub repo.

1. Go to https://share.streamlit.io and sign in with your GitHub account.
2. Click **Create app**, then **Deploy a public app from GitHub**.
3. Fill in:
   - **Repository:** `YOUR-USERNAME/YOUR-REPO`
   - **Branch:** `main`
   - **Main file path:** `app/dashboard.py`
4. Click **Deploy**. The first build takes a few minutes while it installs [requirements.txt](requirements.txt).
5. Copy the URL it gives you (it looks like `https://something.streamlit.app`) and paste it into the Deliverables table in [README.md](README.md). Commit and push that change.

No passwords, API keys or secrets are needed. Every time you `git push`, the live site updates itself.

## 7. Fill in the submission form

The form has four fields. Do sections 5 and 6 first; the links only exist after that. Links lock once you submit, so open each one in a private (incognito) window before pasting it.

| Form field | What to paste | Where it comes from |
|---|---|---|
| **Repository with your SQL or notebook** | `https://github.com/YOUR-USERNAME/YOUR-REPO` | The address of your repo page on GitHub after section 5. |
| **Live dashboard link** | `https://YOUR-APP.streamlit.app` | The address Streamlit Cloud shows after section 6. |
| **Report link** | `https://github.com/YOUR-USERNAME/YOUR-REPO/blob/main/reports/Zippto_Night_Owl_Report.pdf` | On GitHub, open `reports/`, click the PDF, copy the address from the browser bar. The CFO memo is page 1. |
| **What you built, in 3 lines** | The text below | Edit it into your own words; the AI interview starts from it. |

Text for "What you built, in 3 lines" (568 of 600 characters):

```text
What it does: cleans 340k raw Zippto order rows (UTC/IST mix, duplicates, city spellings, test orders, refund rows) into 316,981 delivered orders, answers the 12 questions in SQL, builds night vs day unit economics and reads out the free-delivery experiment.
How it's built: DuckDB SQL pipeline plus Python (bootstrap confidence intervals, novelty trend, forecast), a Streamlit dashboard, and tests that recompute every answer independently in pandas.
Next: test a Rs 15 night fee and a 2-store night footprint in Gurugram and Hyderabad, and add refunds to the margin.
```

The form's "Before you submit" list, and how this project meets each item:

- [ ] **Repo is public and created after the brief unlocked.** Create the GitHub repo new (section 5) and choose Public.
- [ ] **Dashboard opens in an incognito window, filters work.** Open the Streamlit link in a private window and change the City filter.
- [ ] **Report answers all 12 business questions.** They are the last section of the PDF and in `reports/answers.md`.
- [ ] **CFO memo is in the report (1 page).** Page 1 of the PDF.
- [ ] **Queries in the repo match the numbers in the report.** The answer table is generated from `sql/03_answers.sql` by `make all`, and the tests check it.

The final tick box says the repo is public, the links open without a login, and that you did this analysis. Tick it only once you have read the report and can explain it; report section 5 states how AI was used, and you should edit that section so it is true for you.

**Will the deployed site look the same as the local one?** Yes. The colours and light theme are fixed in `.streamlit/config.toml`, and the data it shows is the committed `data/clean/` and `outputs/` files, so the live site shows the same pages and the same numbers as http://localhost:8501.

## 8. If something goes wrong

| Problem | Fix |
|---|---|
| Windows: `python` is not recognized, or it opens the Microsoft Store | Python is not installed or not on PATH. Reinstall from python.org and tick **Add python.exe to PATH**, then open a new terminal. `py run.py setup` also works if the Python launcher is installed. |
| macOS: `python: command not found` | Use `python3` instead of `python`. |
| `No .venv found` or `No module named ...` | Run the `setup` command again. |
| `setup` fails while installing packages | Check the internet connection and run it again. On a company laptop a proxy or firewall may block downloads from pypi.org. |
| Windows: `setup` fails with a "path too long" error | Move the folder somewhere short such as `C:\zippto` and run `setup` again. |
| Dashboard says a file is missing | Run the `all` command to regenerate `data/clean/` and `outputs/`. |
| Port 8501 already in use | Another copy is running. Run the `stop` command, then start it again. |
| Windows Firewall asks about Python | Click **Cancel** or **Allow**; the dashboard works either way because it is only used from your own computer. |
| `git` is not recognized | Install Git (section 4.1) and open a new terminal. |
| `git push` rejected or asks for a password | Sign in through the browser window git opens. A GitHub account password typed in the terminal is not accepted. |
| Streamlit Cloud build fails | Check the main file path is exactly `app/dashboard.py` and that `requirements.txt` is at the top level of the repo. |
