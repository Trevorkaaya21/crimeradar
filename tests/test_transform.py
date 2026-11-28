"""Builds the dbt project on a small synthetic dataset, so SQL mistakes fail CI before they reach main."""

import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import duckdb

from pipeline import config, ingest

ROOT = Path(__file__).resolve().parents[1]
DBT = shutil.which("dbt", path=str(Path(sys.executable).parent)) or shutil.which("dbt")

OFFENSES = [
    ("Simple Assault", "PERSON"),
    ("Robbery", "PROPERTY"),
    ("Theft From Motor Vehicle", "PROPERTY"),
    ("Burglary/Breaking & Entering", "PROPERTY"),
    ("Shoplifting", "PROPERTY"),
    ("Trespass of Real", "SOCIETY"),
]
NEIGHBORHOODS = ["CAPITOL HILL", "QUEEN ANNE", "PIONEER SQUARE", "BALLARD SOUTH"]


def synthetic_rows(n=420):
    start = datetime.now().replace(minute=0, second=0, microsecond=0) - timedelta(days=420)
    rows = []
    for i in range(n):
        at = start + timedelta(days=i, hours=(i * 7) % 24)
        reported = at + timedelta(hours=6 + (i % 5) * 30)
        offense, against = OFFENSES[i % len(OFFENSES)]
        redacted = i % 10 == 0
        rows.append({
            "offense_id": str(1000 + i),
            "report_number": f"2026-{i:06d}",
            "offense_date": at.strftime("%Y-%m-%dT%H:%M:%S.000"),
            "report_date_time": reported.strftime("%Y-%m-%dT%H:%M:%S.000"),
            "nibrs_offense_code_description": offense,
            "nibrs_crime_against_category": against,
            "block_address": "REDACTED" if redacted else f"{i}XX BLOCK OF PINE ST",
            "latitude": None if redacted else str(47.60 + (i % 9) * 0.01),
            "longitude": None if redacted else str(-122.33 + (i % 7) * 0.01),
            "neighborhood": NEIGHBORHOODS[i % len(NEIGHBORHOODS)],
            "precinct": "East",
        })
    return rows


def test_dbt_build_on_synthetic_data(tmp_path):
    assert DBT, "dbt is not installed in this environment"
    bronze = tmp_path / "bronze" / "spd_incidents.parquet"
    ingest.write_parquet(ingest.to_frame(synthetic_rows(), "2026-11-27T00:00:00+00:00"), bronze)
    (tmp_path / "warehouse").mkdir()

    env = {**os.environ, "CRIMERADAR_DATA_DIR": str(tmp_path), "DBT_LOG_PATH": str(tmp_path / "logs")}
    result = subprocess.run(
        [DBT, "build", "--project-dir", "transform", "--profiles-dir", "transform",
         "--target-path", str(tmp_path / "target")],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout[-3000:]

    with duckdb.connect(str(tmp_path / "warehouse" / "crimeradar.duckdb"), read_only=True) as con:
        lenses = dict(con.execute("select lens, count(*) from fct_incidents group by lens").fetchall())
        assert set(lenses) == {"walk", "park", "home", "other"}
        assert con.execute("select count(*) from fct_incidents where is_location_redacted").fetchone()[0] == 42
        assert con.execute("select count(*) from agg_report_completeness").fetchone()[0] == 90
