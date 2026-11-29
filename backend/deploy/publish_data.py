"""Publish the API's data files to the GitHub Release `data-latest` (run by .github/workflows/publish-data.yml).

The free Render web service downloads them on every start (app/data_download.py). Everything here is
public open data: Seattle Police crime reports, OpenStreetMap and official hazard layers.

    GH_TOKEN=... python backend/deploy/publish_data.py [--dry-run]
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from app import config, data_download  # noqa: E402

TAG = "data-latest"
FILES = [
    "exports/app/incidents.parquet",
    "exports/app/analysis_window.parquet",
    "backend/safe_places.parquet",
    "backend/parking.parquet",
    "backend/hazard_zones.parquet",
    "backend/hazard_zone_footprints.parquet",
    "backend/sources.json",
    "backend/cell_hazard_exposure.parquet",
    "backend/cell_terrain.parquet",
]
NOTES = ("Data files for the CrimeRadar API, rebuilt every day by the 'Publish data for the API' workflow. "
         "Sources: Seattle Police Department crime data (data.seattle.gov), (c) OpenStreetMap contributors "
         "(ODbL), City of Seattle, FEMA, Washington DNR and USGS hazard layers, AWS Terrain Tiles.")


def data_as_of() -> str | None:
    import duckdb
    path = config.data_dir() / "exports" / "app" / "analysis_window.parquet"
    value = duckdb.connect().execute(f"select data_as_of from read_parquet('{path}')").fetchone()[0]
    return value.isoformat() if value else None


def gh(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], cwd=REPO, capture_output=True, text=True)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dry-run", action="store_true", help="build the folder and manifest, upload nothing")
    args = p.parse_args()
    files = {rel: config.data_dir() / rel for rel in FILES}
    missing = [rel for rel, path in files.items() if not path.exists()]
    if missing:
        raise SystemExit("missing data files, nothing published: " + ", ".join(missing))
    stage = config.data_dir() / "release"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    for rel, path in files.items():
        shutil.copy2(path, stage / Path(rel).name)
    built = datetime.now(timezone.utc).isoformat(timespec="seconds")
    manifest = data_download.write_manifest(stage, files, data_as_of(), built)
    total = sum(f.stat().st_size for f in stage.iterdir()) / 1e6
    print(f"{len(files)} files, {total:.1f} MB, data as of {data_as_of()}")
    if args.dry_run:
        return 0
    if gh("release", "view", TAG).returncode != 0:
        made = gh("release", "create", TAG, "--title", "Data for the API (updated daily)", "--notes", NOTES,
                  "--latest=false")
        if made.returncode != 0:
            raise SystemExit(f"could not create the release: {made.stderr.strip()}")
    assets = [str(stage / Path(rel).name) for rel in FILES]
    up = gh("release", "upload", TAG, *assets, "--clobber")
    if up.returncode != 0:
        raise SystemExit(f"upload failed: {up.stderr.strip()}")
    up = gh("release", "upload", TAG, str(manifest), "--clobber")   # last: switches readers to the new set
    if up.returncode != 0:
        raise SystemExit(f"manifest upload failed: {up.stderr.strip()}")
    print(f"published to release {TAG} at {built}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
