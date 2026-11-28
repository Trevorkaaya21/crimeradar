"""Settings for the pipeline. Each can be overridden with an environment variable (see .env.example)."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Seattle Police Department "SPD Crime Data: 2008-Present" on data.seattle.gov.
DATASET_ID = "tazs-3rd5"
RESOURCE_URL = f"https://data.seattle.gov/resource/{DATASET_ID}.json"
METADATA_URL = f"https://data.seattle.gov/api/views/{DATASET_ID}.json"

# Columns kept from the source. Everything is stored as text in bronze; dbt casts types later.
COLUMNS = (
    "offense_id",
    "report_number",
    "offense_date",
    "report_date_time",
    "nibrs_group_a_b",
    "nibrs_crime_against_category",
    "offense_category",
    "offense_sub_category",
    "nibrs_offense_code",
    "nibrs_offense_code_description",
    "shooting_type_group",
    "block_address",
    "latitude",
    "longitude",
    "beat",
    "sector",
    "precinct",
    "neighborhood",
    "reporting_area",
    "census_block_2020",
)

# Rows per API request. 50,000 rows is about 30 MB of JSON and takes roughly 25 seconds.
PAGE_SIZE = 50_000

# The city publishes in Seattle local time.
TIMEZONE = "America/Los_Angeles"

# Re-download everything once a week, so corrections older than the window are picked up too.
FULL_REFRESH_EVERY_DAYS = 7


def _int_env(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    return int(value) if value else default


def years_back() -> int:
    """Years of history before the current year. 2 means from Jan 1 two years ago."""
    return _int_env("CRIMERADAR_YEARS_BACK", 2)


def window_days() -> int:
    """Days re-downloaded on each sync. 90 days catches all but about 1.7% of late reports."""
    return _int_env("CRIMERADAR_WINDOW_DAYS", 90)


def data_dir() -> Path:
    value = os.environ.get("CRIMERADAR_DATA_DIR", "").strip()
    path = Path(value) if value else ROOT / "data"
    return path if path.is_absolute() else ROOT / path


def app_token() -> str | None:
    return os.environ.get("SOCRATA_APP_TOKEN", "").strip() or None


def bronze_path() -> Path:
    return data_dir() / "bronze" / "spd_incidents.parquet"


def state_path() -> Path:
    return data_dir() / "bronze" / "_state.json"


def warehouse_path() -> Path:
    return data_dir() / "warehouse" / "crimeradar.duckdb"


def exports_dir() -> Path:
    return data_dir() / "exports"


def charts_dir() -> Path:
    return ROOT / "presentation" / "charts"
