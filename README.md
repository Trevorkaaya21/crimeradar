# CrimeRadar

Seattle crime data, filtered for what you're doing and when. CrimeRadar suggests walking routes and
parking spots using only the crimes that matter for that activity, at that hour, and says what the
data can't tell you.

## How the data flows

```mermaid
flowchart LR
    API["Seattle Police API<br/>data.seattle.gov"] -->|"daily: last 90 days<br/>weekly: full refresh"| BRONZE[("Bronze<br/>raw Parquet")]
    BRONZE -->|"dbt staging"| SILVER["Silver<br/>typed, cleaned, lenses"]
    SILVER -->|"dbt marts"| GOLD[("Gold<br/>DuckDB warehouse")]
    GOLD --> TABLEAU["Tableau CSVs"]
    GOLD --> APP["Parquet for the API"]
    GOLD --> CHARTS["Slide charts"]
    CRON["GitHub Actions<br/>every day 17:30 UTC"] -.->|"runs"| API
```

- **Ingest** (`pipeline/ingest.py`): the city replaces its whole dataset every day, so there is no
  "changed since yesterday" query. Each run re-downloads every row whose offense or report date is
  in the last 90 days (catching late reports and corrections), and once a week it re-downloads all
  history. History starts on Jan 1 two years ago: about 229,000 rows, a 10 MB file.
- **Transform** (`transform/`, dbt + DuckDB): bronze → silver → gold, with 30 data tests.
- **Export** (`pipeline/export.py`): CSVs for Tableau and Parquet files for the backend.
- **Charts** (`pipeline/charts.py`): six slide-ready charts in `presentation/charts/`.

Details: [docs/data-pipeline.md](docs/data-pipeline.md).

## Quick start

```bash
make setup      # once: creates .venv and installs everything
make refresh    # download, build, test, export and draw charts (about 3 minutes the first time)
make test       # Python tests + a dbt build on synthetic data
make docs       # dbt docs with the lineage graph at http://localhost:8080
```

No account or key is needed. Optional settings are in `.env.example`.

## Who owns what

| Folder | Owner | What lives there |
| --- | --- | --- |
| `pipeline/`, `transform/`, `presentation/` | A: data and ML | Ingestion, dbt models, exports, charts, the risk model |
| `backend/` | B: backend and AI | Scoring API, AI trip assistant, trip simulation |
| `frontend/` | C: frontend and product | The app, map, lens switcher, time slider |
| `docs/` | everyone | Pipeline design, [data contract](docs/data-contract.md), [Tableau guide](docs/tableau.md) |

**Working together:** a branch and a pull request for every change, reviewed by one teammate. CI
runs the tests on every pull request. Never commit `.env` or anything in `data/`.

## What the data says (Nov 2025 to Oct 2026)

- 84% of reports are crimes that can't happen to someone walking; 16% can (the walk lens).
- Each lens peaks at a different hour: walk 8pm, park 6pm, home (burglary) 4am.
- Walker crimes run 38% higher on weekend nights than weeknights.
- Only 57% of reports are filed within a day of the crime, and 91% within 14 days.
- The city hides the location of about 15% of reports (40% of walk-lens crimes) to protect victims.

## Skills this project shows

Incremental ELT with API paging and retries · medallion architecture (bronze, silver, gold) · dbt
models, seeds, macros, tests and lineage docs · DuckDB and Parquet · data quality testing with dbt
and pytest · CI and scheduled pipelines with GitHub Actions · data storytelling with matplotlib and
Tableau · handling sensitive data responsibly (redaction, reporting delays, honest labels).
