"""Write gold tables out of the DuckDB warehouse for the people and apps that use them.

data/exports/tableau/*.csv  - for Tableau (Desktop Public Edition reads CSV)
data/exports/app/*.parquet  - for the backend (team member B)
"""

from __future__ import annotations

import duckdb

from . import config

# Row-level incidents, trimmed to what a dashboard or the API needs.
INCIDENTS = """
    select
        offense_id, offense_at, offense_day, offense_hour, day_of_week,
        dayname(offense_at) as day_name,
        is_time_known, is_night, lens, offense, crime_against, offense_category,
        neighborhood, precinct, beat, latitude, longitude, has_location, is_location_redacted,
        round(report_lag_days, 2) as report_lag_days
    from fct_incidents
"""

TABLES = {
    "incidents": INCIDENTS,
    "lens_mix": "select * from agg_lens_mix",
    "hourly_by_lens": "select * from agg_hourly_by_lens",
    "neighborhood_ranks": "select * from agg_neighborhood_ranks",
    "report_completeness": "select * from agg_report_completeness",
    "daily_by_lens": "select * from agg_daily_by_lens",
    "analysis_window": "select * from analysis_window",
}


def run(log=print) -> None:
    warehouse = config.warehouse_path()
    if not warehouse.exists():
        raise SystemExit("No warehouse yet: run `make transform` first.")
    tableau_dir, app_dir = config.exports_dir() / "tableau", config.exports_dir() / "app"
    tableau_dir.mkdir(parents=True, exist_ok=True)
    app_dir.mkdir(parents=True, exist_ok=True)

    with duckdb.connect(str(warehouse), read_only=True) as con:
        for name, query in TABLES.items():
            csv_path, parquet_path = tableau_dir / f"{name}.csv", app_dir / f"{name}.parquet"
            con.execute(f"copy ({query}) to '{csv_path}' (header, delimiter ',')")
            con.execute(f"copy ({query}) to '{parquet_path}' (format parquet)")
            rows = con.execute(f"select count(*) from ({query})").fetchone()[0]
            log(f"  {name}: {rows:,} rows")
    log(f"Wrote CSVs to {tableau_dir} and Parquet files to {app_dir}")
