"""Backend settings. Each one can be overridden with an environment variable."""

from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TIMEZONE = "America/Los_Angeles"


def data_dir() -> Path:
    """Same folder the pipeline writes to (CRIMERADAR_DATA_DIR, default data/)."""
    value = os.environ.get("CRIMERADAR_DATA_DIR", "data")
    path = Path(value)
    return path if path.is_absolute() else REPO / path


def app_exports() -> Path:
    """Parquet files from `make export` (see docs/data-contract.md)."""
    return Path(os.environ.get("CRIMERADAR_APP_EXPORTS", data_dir() / "exports" / "app"))


def backend_data() -> Path:
    """Files the backend builds itself: safe places, hazard zones, parking, caches."""
    return Path(os.environ.get("CRIMERADAR_BACKEND_DATA", data_dir() / "backend"))


def offline() -> bool:
    """True in tests: never call the free public services (routing, geocoding, alert feeds)."""
    return os.environ.get("CRIMERADAR_OFFLINE", "") not in ("", "0", "false")


def cors_origins() -> list[str]:
    return os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",")


# Free public services. All are open source and free to use within their usage policies.
OSRM_URL = os.environ.get("OSRM_URL", "https://routing.openstreetmap.de")          # FOSSGIS OSRM
VALHALLA_URL = os.environ.get("VALHALLA_URL", "https://valhalla1.openstreetmap.de")  # FOSSGIS Valhalla
PHOTON_URL = os.environ.get("PHOTON_URL", "https://photon.komoot.io")                 # geocoding
USER_AGENT = "crimeradar-student-project (+https://github.com/Trevorkaaya21/crimeradar)"
