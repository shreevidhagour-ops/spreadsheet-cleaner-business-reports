<p align="center">
  <img src="assets/logo.svg" alt="SmartSheet" height="56">
</p>

<h3 align="center">From messy spreadsheets to business-ready reports.</h3>

<p align="center">
  Upload a CSV or Excel file and SmartSheet finds missing values, duplicates and invalid entries,
  fixes them with changes you preview first, and turns the result into a formatted Excel report
  you can share.
</p>

<p align="center">
  <a href="#installation-windows">Install</a> ·
  <a href="#running-the-application">Run</a> ·
  <a href="#running-the-tests">Tests</a> ·
  <a href="reports/SmartSheet_Complete_Project_Documentation_v2.pdf">Full documentation (PDF)</a>
</p>

![SmartSheet home page](docs/images/home.png)

---

## Contents

- [Overview](#overview)
- [The problem](#the-problem)
- [Features](#features)
- [Screenshots](#screenshots)
- [Technology stack](#technology-stack)
- [Architecture](#architecture)
- [Installation (Windows)](#installation-windows)
- [Running the application](#running-the-application)
- [Running the tests](#running-the-tests)
- [Datasets](#datasets)
- [Using the engine without the UI](#using-the-engine-without-the-ui)
- [Project structure](#project-structure)
- [Limitations](#limitations)
- [Roadmap](#roadmap)
- [Documentation](#documentation)
- [Privacy and security](#privacy-and-security)

## Overview

SmartSheet is a Python web application, built with Streamlit, pandas and OpenPyXL, that turns
a messy CSV or Excel spreadsheet into reliable data and a formatted Excel report. It is
designed for small business owners, coaching and educational institutes, retailers,
accountants, consultants and small operations teams.

It guides the user through six steps:

| # | Step | Page |
|---|---|---|
| 1 | Upload spreadsheet | Upload spreadsheet |
| 2 | Review issues | Review issues |
| 3 | Preview cleaning | Clean data |
| 4 | Apply corrections | Clean data |
| 5 | Explore insights | Business insights |
| 6 | Download report | Reports & downloads |

Uploaded files are processed in the app server's memory for the current session; SmartSheet
never saves them to disk and the original upload is never modified. Run locally, that server
is your own computer. On a hosted copy, such as one on Streamlit Community Cloud, files are
uploaded to and processed on that platform's servers: see
[Privacy and security](#privacy-and-security).

## The problem

Spreadsheets collected from shops, schools, warehouses or colleagues rarely arrive clean:

- **Missing values**: empty customer IDs, cities or prices.
- **Duplicates**: the same order or student entered twice, sometimes with conflicting values.
- **Invalid values**: dates such as `2025-04-31` or `TBD`, negative quantities, prices typed as text.
- **Inconsistent labels**: `Elec`, `electronics` and `Electronics` for one category; stray spaces.
- **Broken calculations**: a `Total_Amount` that does not equal `Quantity × Unit_Price`.

Fixing these by hand is slow, error-prone and leaves no record of what changed, and figures
computed on uncleaned data are simply wrong. SmartSheet makes the cleaning explicit,
previewable and fully reported.

## Features

**Guided workflow**
- A six-step stepper on every page, a sidebar progress bar (`2 of 6 steps · next: preview cleaning`)
  and a *Continue* button at the end of each page.
- A landing page for first-time visitors, which becomes a workspace once a file is loaded.

**Finding problems**
- CSV (comma, semicolon, tab or pipe) and Excel `.xlsx` with sheet selection, up to 50 MB.
- Every cell is loaded as text first, so raw values such as `1,299`, `TBD` or ` Pune ` reach the checks unchanged.
- A row-based data-quality score (0–100) with four dimensions: completeness, uniqueness, validity, consistency.
- Plain-language finding cards: what was found, why it matters, what to do, and the impact (high, medium, low).

**Cleaning you control**
- Trimming, spelling and category correction, capitalisation, duplicate and repeated-ID removal,
  number and date conversion, business rules, recalculated totals, and per-column missing-value handling.
- **Preview before apply**: a before/after table, a summary of what each operation changes, and
  every removed row with its reason and original row number. Nothing changes until you apply,
  and *Reset to original* is always available.

**Insights and reports**
- Retail, student and inventory files are recognised from their column names and get business
  views: key takeaways in plain sentences, metric cards and charts. Any other file gets a general profile.
- A formatted Excel report of up to 13 sheets (cleaned data, quality summary, removed rows,
  invalid values, statistics, business tables), or the cleaned data alone as Excel or CSV.
- A real **sample report**, built from the synthetic retail demo, downloadable from the home page.

**Product details**
- An optional **service-enquiry** section whose contact details come only from environment
  variables. Nothing is invented, and malformed values are ignored.
- A responsive layout. The stepper, cards and buttons reflow on narrower windows.
- Safe with spreadsheets: formulas and macros are never run, and exported text that starts
  with `=` is stored as text, never as a formula.

## Screenshots

All screenshots show the synthetic retail demo dataset.

| Review issues | Clean data: preview |
|---|---|
| ![Review issues](docs/images/review-issues.png) | ![Cleaning preview](docs/images/clean-preview.png) |
| **Business insights** | **Reports & downloads** |
| ![Business insights](docs/images/insights.png) | ![Reports and downloads](docs/images/reports.png) |

The full-page screenshots of every page, including a narrow-window capture, are in
[`reports/screenshots/redesign/`](reports/screenshots/redesign/).

## Technology stack

| Technology | Version tested | Role |
|---|---|---|
| Python | 3.13.14 | Language |
| Streamlit | 1.69.0 | Web UI, navigation, session state |
| pandas | 3.1.2 | Tabular processing (string dtype keeps raw text intact) |
| NumPy | 2.5.5 | Vectorised masks for validation and scoring |
| OpenPyXL | 3.1.5 | Reading `.xlsx` and writing formatted workbooks |
| Plotly | 7.2.0 and 7.3.0 | Interactive charts (`plotly>=7.2`; a fresh install currently gets 7.3.0, and the full test suite passed with both) |
| pytest / pytest-cov | 9.2.0 / 7.1.0 | Tests and coverage; Streamlit AppTest for UI tests |

No paid APIs, AI services, web fonts or external assets are used. A local copy works offline.

## Architecture

```mermaid
flowchart TD
    B["Browser (local or hosted)"] --> P["Presentation: app.py + views/ (six pages)"]
    P --> C["Application layer: components/<br/>services · state · ui · charts · theme<br/>insights · product · brand"]
    C --> E["Core engine: src/<br/>data_loader · validators · data_cleaner<br/>data_analyzer · report_generator · schema · presets"]
    E --> L["pandas · NumPy · OpenPyXL"]
    S[("st.session_state<br/>one dataset: original,<br/>preview, cleaned")]
    C <-.-> S
```

- **`src/`: the engine.** Pure Python and pandas, with no UI code; reusable from scripts.
  Four design rules: inputs are never modified, everything is loaded as text, there is no
  judgement without an explicit rule, and every change is reported.
- **`components/`: the application layer.** `services.py` is the only place pages call the
  engine. `insights.py`, `product.py` and `brand.py` turn engine results into findings,
  takeaways, before/after summaries, the sample report and product wording. None of these
  four modules imports Streamlit, so all are unit-tested directly.
- **`views/`: the pages.** They display data and call services; they contain no processing logic.
- **Data protection.** The original DataFrame is created once at load time and never modified.
  Cleaning works on a copy, the preview is held separately until applied, and the applied
  result is stored next to the original rather than in its place.

The cleaning pipeline always runs in this order: text fixes → exact duplicates → repeated IDs
→ numbers → dates → cross-column rules → missing values → recalculated columns. Duplicates are
removed before any filter, so the first occurrence of a record is the one that is judged.

## Installation (Windows)

Requirements: **Python 3.13** (from [python.org](https://www.python.org/downloads/) or the
Microsoft Store) and PowerShell.

```powershell
# 1. Open PowerShell in the folder that contains app.py
cd C:\path\to\SmartSheet

# 2. Create and activate a virtual environment
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1          # cmd.exe: .venv\Scripts\activate.bat

# 3. Install the dependencies
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt   # optional: coverage reports
```

If PowerShell refuses to run the activation script, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or skip activation and call
`.venv\Scripts\python.exe` directly, as in the commands below.

On macOS or Linux, use `python3 -m venv .venv`, `source .venv/bin/activate` and `.venv/bin/python`.

## Running the application

```powershell
.venv\Scripts\python.exe -m streamlit run app.py
```

The app opens at <http://localhost:8501>. `.streamlit/config.toml` does not set
`server.address`, so that hosting platforms can reach the app; as a result, a local copy may
also be reachable from other devices on your network. To keep it on this computer only, start
it like this instead:

```powershell
.venv\Scripts\python.exe -m streamlit run app.py --server.address localhost
```

On the home page, click
**Try a demo dataset**, or **Upload a spreadsheet**, and follow the six steps. Press `Ctrl+C`
in the terminal to stop the server.

### Optional: service-enquiry contact

No contact details are built in. To show yours in the enquiry section, set environment
variables in the same PowerShell window before starting the app. Any that are missing or
malformed are not shown.

```powershell
$env:SMARTSHEET_CONTACT_NAME  = "Your business name"
$env:SMARTSHEET_CONTACT_EMAIL = "you@example.com"        # shown as an "Email an enquiry" button
$env:SMARTSHEET_CONTACT_PHONE = "+00 0000 000000"
$env:SMARTSHEET_CONTACT_URL   = "https://example.com"    # http/https only
.venv\Scripts\python.exe -m streamlit run app.py
```

The enquiry button only opens the visitor's own email program; the app sends nothing itself.
There are no payments, subscriptions or accounts.

## Running the tests

```powershell
.venv\Scripts\python.exe -m pytest                                        # all tests
.venv\Scripts\python.exe -m pytest tests\test_product_features.py          # one file
.venv\Scripts\python.exe -m pytest --cov=src --cov=components --cov-report=term-missing
```

Latest verified run (Python 3.13.14, Windows): **554 passed, 0 failed**, with **98%**
statement coverage of `src/` and `components/`.

| Area | Test files | Tests |
|---|---|---:|
| Synthetic data | `test_datasets`, `test_metadata`, `test_reproducibility`, `test_fixtures`, `test_validation`, `test_io_utils` | 129 |
| Core engine | `test_schema`, `test_data_loader`, `test_validators`, `test_data_cleaner`, `test_data_analyzer`, `test_report_generator`, `test_presets`, `test_engine_integration` | 261 |
| Application | `test_app_services`, `test_app_ui` (the real app run headlessly with Streamlit AppTest) | 109 |
| Product features | `test_product_features` | 55 |
| **Total** | 17 files | **554** |

Highlights: engine results are checked against expected values recorded independently when
the data was generated, and the cleaner is compared cell by cell with a separate reference
implementation. Every edge-case fixture is loaded on every page. Snapshots confirm the
original data is unchanged after every operation.

AppTest cannot operate the file-upload widget, so the UI tests load uploads through the same
function the Upload page calls (`services.load_uploaded_file`). Real uploads were verified in
a browser.

## Datasets

> **All data in this repository is synthetic.** Every record, name, ID, product, supplier and
> amount was generated by seeded code in `scripts/` and contains deliberate errors for
> demonstration and testing. None of it describes real people or businesses.

| Dataset | File | Rows | Seed | Rows after cleaning |
|---|---|---:|---:|---:|
| Retail sales | `data/demo/retail_sales.csv` / `.xlsx` | 1,000 | 42 | 896 |
| Student management | `data/demo/student_management.csv` / `.xlsx` | 300 | 7 | 242 |
| Inventory management | `data/demo/inventory_management.csv` / `.xlsx` | 500 | 99 | 439 |
| Retail validation (hold-out) | `data/validation/retail_validation.csv` / `.xlsx` | 400 | 314159 | 352 |

- **Injected problems.** These are missing values, exact and conflicting duplicates, impossible
  or non-ISO dates, zero, negative or non-numeric numbers, non-canonical categories, padded
  whitespace, bad capitalisation and wrong totals. Each is applied to its own rows, so every
  count is exact.
- **Metadata.** `data/metadata/<dataset>_metadata.json` records the seed, the CSV's SHA-256,
  every count, the injection log, the cleaning assumptions and the expected results (for
  retail: 896 rows, revenue 3,900,900.00, 696 customers).
- **Edge-case fixtures.** `data/fixtures/` holds seven small files (empty, header-only,
  all-null columns, only duplicates, invalid dates, invalid numbers, missing required columns),
  described in `fixtures_manifest.json`.
- **Validation set.** `retail_validation` is an independent hold-out with a different seed,
  ID range and year. Tests confirm it does not overlap the development data.

To check the data against the generator, or recreate it:

```powershell
.venv\Scripts\python.exe scripts\generate_datasets.py --dry-run   # compare with disk, write nothing
.venv\Scripts\python.exe scripts\generate_datasets.py             # create, or confirm unchanged
```

The generator refuses to overwrite a file whose content differs unless `--force` is given.

## Using the engine without the UI

```python
from src.data_loader import load_file
from src.validators import validate_dataset
from src.data_cleaner import clean_dataframe
from src.data_analyzer import analyze_dataframe
from src.presets import detect_preset, get_preset
from src.report_generator import write_report

loaded = load_file("data/demo/retail_sales.csv")          # or .xlsx, bytes, an upload
preset = get_preset(detect_preset(loaded.df.columns))      # "retail"
validation = validate_dataset(loaded.df, preset.schema)    # problems before cleaning
cleaning = clean_dataframe(loaded.df, preset.cleaning)     # cleaned copy + full change report
business = preset.summary(cleaning.cleaned)                # revenue, top city, ...
write_report("retail_report.xlsx", cleaning.cleaned, validation=validation,
             cleaning=cleaning, analysis=analyze_dataframe(cleaning.cleaned),
             business=business)
```

A `CleaningResult` holds the cleaned copy plus `steps` (rows removed and cells changed per
step), `removed_rows` (each with its spreadsheet row number and the step that removed it),
`invalid_values` (each invalid cell and the action taken) and `unrecognized_values`.

## Project structure

```
SmartSheet/
├── app.py                    Streamlit entry point: theme, navigation, sidebar
├── views/                    one script per page
│   ├── dashboard.py          Home (landing page / workspace)
│   ├── upload.py             Upload spreadsheet
│   ├── quality.py            Review issues
│   ├── cleaning.py           Clean data
│   ├── analysis.py           Business insights
│   └── reports.py            Reports & downloads
├── components/               application layer
│   ├── services.py           engine calls for the pages (no Streamlit)
│   ├── state.py              session state, widget memory, workflow progress
│   ├── insights.py           findings, cleaning explanations, takeaways, workflow steps
│   ├── product.py            sample report, preview checks
│   ├── brand.py              product wording, configurable enquiry contact
│   ├── ui.py  charts.py  theme.py
├── src/                      core engine
│   ├── data_loader.py  validators.py  data_cleaner.py  data_analyzer.py
│   └── report_generator.py  schema.py  presets.py
├── scripts/                  synthetic data generation (seeded, overwrite-safe)
├── data/
│   ├── demo/                 three demo datasets (.csv + .xlsx)
│   ├── validation/           independent hold-out set (.csv + .xlsx)
│   ├── fixtures/             seven edge-case files
│   └── metadata/             dataset metadata and the fixtures manifest
├── tests/                    pytest suite (17 test files)
├── docs/images/              screenshots used in this README
├── reports/                  documentation PDFs and full-page screenshots
├── assets/                   logo.svg, icon.svg
├── .streamlit/config.toml    theme, 50 MB upload limit, usage statistics off (local runs)
├── requirements.txt          runtime dependencies
├── requirements-dev.txt      adds pytest-cov
└── pytest.ini
```

Pages live in `views/` rather than `pages/`. A folder named `pages/` makes Streamlit 1.69 use
its older multipage mode, which skips `app.py` when a page is opened by direct link.

## Limitations

- **Session-only data.** Reloading the tab or restarting the server clears the dataset,
  cleaning and progress. Export anything you want to keep.
- **One dataset at a time, up to 50 MB.** Each page computes its checks the first time it is
  shown, which can take a few seconds for large files.
- **File types.** Only `.csv` and `.xlsx` are supported (no `.xls`, `.xlsm` or `.ods`).
  Formulas are never calculated: a formula cell shows the value Excel last saved with it.
- **Business views and takeaways.** These exist only for retail, student and inventory data
  with the expected column names (at least 75% match). Other files get the general profile.
- **Dates.** Dates are read only with the formats you choose. An ambiguous date such as
  `03/04/2025` is read the way the first matching format says.
- **Before and after.** The comparison covers counts and scores, not a cell-by-cell
  difference, because the engine renumbers cleaned rows. Removed rows and invalid values are
  listed in full.
- **Invalid-value action.** When preset business rules are on, each rule's own action (for
  retail: remove the row) takes precedence over the general choice. The page does not yet say
  so, but the preview shows the action used.
- **Sample report.** It is built the first time the home page opens after the server starts
  (about 3 seconds).
- **Enquiry section.** Until contact variables are set, it shows a setup note to every visitor.
- **No accounts or access control.** Anyone who can open the app can use it. The project is
  configured for Streamlit Community Cloud, where a public app is open to anyone with the
  link, runs with limited memory (large uploads may fail) and sleeps after 12 hours without
  visitors.
- **Testing scope.** The layout was checked in Microsoft Edge at 1440 and 820 px widths. Phone
  screens and other browsers were not tested.

## Roadmap

These are proposals. **None of them is implemented yet.**

- User accounts, access control and optional persistent storage for hosted use.
- More formats: `.xls`, `.xlsm` (without running macros), `.ods`, JSON, Parquet; PDF report output.
- Larger files via chunked or Arrow-backed processing and background jobs.
- More cleaning rules: fuzzy matching of misspelt labels, outlier detection, email and phone validation.
- Reusable cleaning recipes, scheduled reports and a cell-level before/after view.
- Advanced analytics: forecasting, customer segmentation, ABC inventory analysis.

## Documentation

- **[Complete Project Documentation, Edition 2 (PDF, 51 pages)](reports/SmartSheet_Complete_Project_Documentation_v2.pdf)**:
  the current documentation. It covers the product, the six-step workflow, architecture,
  datasets, modules, test results and limitations, with screenshots of every page.
- Full-page screenshots of the current interface: [`reports/screenshots/redesign/`](reports/screenshots/redesign/).

## Privacy and security

> **Public demo:** if you use a public hosted copy of SmartSheet, upload only sample or
> non-confidential data. Do not upload personal, financial or otherwise sensitive spreadsheets.

**What SmartSheet itself does, wherever it runs**

- Uploaded files are held in the server's memory for your session. SmartSheet does not write
  them to disk, keeps them only as part of the session's state, and does not send them to any
  other service. Downloads are built in memory when you request them.
- This is a description of the application's behaviour, not a guarantee of privacy or
  confidentiality. While a session is active, the file exists in the server's memory, and the
  operator of that server (you, locally; the hosting provider, when hosted) controls the
  machine it runs on.

**Running locally**

- Files travel only from your browser to the Streamlit server on your own computer.
- Streamlit usage statistics are switched off in `.streamlit/config.toml`, and only the error
  type and message are shown in the browser, not stack traces.
- Start the app with `--server.address localhost` (see
  [Running the application](#running-the-application)) to stop other devices on your network
  from opening it.

**Hosted on Streamlit Community Cloud**

- Uploaded files are sent over the internet to Streamlit Community Cloud and processed on its
  servers. Its own terms and privacy policy apply to that processing.
- The platform overrides some settings: it collects Streamlit usage statistics
  (`gatherUsageStats`), hides error details from the browser (`showErrorDetails`) and sets
  `runOnSave`. These are platform settings, not changes to SmartSheet.
- A public app can be opened by anyone with its link, and there are no user accounts.
- No secrets, API keys or passwords are required to run the app.

**For contributors**

- Never commit real or confidential spreadsheets. `.gitignore` excludes `.env` files,
  `.streamlit/secrets.toml`, and spreadsheets in the project root or in `private/`,
  `uploads/`, `outputs/` or `exports/`.

## License

SmartSheet is released under the [MIT License](LICENSE).
