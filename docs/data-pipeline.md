# Data pipeline design

## Source

[SPD Crime Data: 2008-Present](https://data.seattle.gov/d/tazs-3rd5), one row per offense, read
through the city's Socrata API. Facts measured on Nov 27, 2026 that shaped the design:

| Fact | Number | Design choice |
| --- | --- | --- |
| Whole dataset replaced daily | all 1,577,511 rows get a new timestamp each day | No "changed since" query; re-pull a rolling window |
| Reports filed more than 7 / 30 / 90 days after the offense | 12.1% / 3.9% / 1.7% | 90-day window, plus a full refresh every 7 days |
| Rows since Jan 1, 2024 | 228,924 (10 MB Parquet) | Keep 2 years plus the current year by default |
| Download speed | about 25 seconds per 50,000 rows | 50,000-row pages; first run takes about 2 minutes |
| Offense IDs listed twice | 2 (same offense, two shooting types) | Bronze keeps both; silver keeps the more severe |
| Locations redacted by the city | 15.4% of reports, 40% of walk-lens crimes | Flag `is_location_redacted`; routes use located rows only |

## Ingest (bronze)

`python -m pipeline ingest` (or `make ingest`) decides what to do on each run:

1. **Full**: no local data yet, the history setting changed, or the last full refresh was 7 or
   more days ago. Downloads every row with an offense date on or after Jan 1 two years ago.
2. **Skip**: the city has not published since the last run.
3. **Window**: downloads rows whose offense date or report date is in the last 90 days, removes
   those rows from the local copy (so deletions upstream disappear too), adds the fresh ones, and
   drops rows older than the history start.

Bronze stores the source's text values untouched in `data/bronze/spd_incidents.parquet`, and
`data/bronze/_state.json` records what each run did. Settings: `CRIMERADAR_YEARS_BACK`,
`CRIMERADAR_WINDOW_DAYS`, optional `SOCRATA_APP_TOKEN` for higher rate limits.

## Transform (silver and gold, dbt + DuckDB)

| Layer | Model | What it does |
| --- | --- | --- |
| Silver | `stg_spd__incidents` | Casts types, turns "" and "-" into NULL, one row per offense |
| Silver | `int_incidents_enriched` | Adds the lens (from `seeds/offense_lenses.csv`), hour, weekday, known-time flag, report delay, redaction and location flags |
| Gold | `fct_incidents` | Clean row-level table; adds `is_night` (8pm to 5am) |
| Gold | `analysis_window` | Last 12 full months (the current month is still filling in) |
| Gold | `agg_lens_mix`, `agg_hourly_by_lens`, `agg_neighborhood_ranks`, `agg_report_completeness`, `agg_daily_by_lens` | The numbers behind the charts, Tableau and the app |

**Tests** (`make transform` runs them): unique and not-null offense IDs, accepted lens values,
no future offenses, at least 95% of non-redacted rows located inside Seattle, plus warnings when
the data is more than 3 days old or the walk share leaves 10% to 25% (a sign the offense names
changed). `tests/test_transform.py` builds the whole project on synthetic data in CI.

**Lineage graph for slides:** `make docs`, open http://localhost:8080, click the graph icon at the
bottom right, and take a screenshot.

## Schedule

`.github/workflows/data-refresh.yml` runs `make refresh` every day at 17:30 UTC (after the city's
update around 16:00 UTC) and on demand from the Actions tab. It caches bronze between runs and
uploads `data/exports/` and the charts as the `crimeradar-data` artifact for 14 days. On a private
repo each run uses about 3 of the 2,000 free GitHub Actions minutes a month.

## Adding a model

1. Add `transform/models/marts/<name>.sql` using `{{ ref('fct_incidents') }}`.
2. Describe it and add tests in `transform/models/marts/_marts.yml`.
3. Run `make transform`; add it to `TABLES` in `pipeline/export.py` if Tableau or the app needs it.
