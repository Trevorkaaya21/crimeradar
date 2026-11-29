"""Shared fixtures: a small synthetic incidents.parquet (no download needed), a fake router, and small
geodata files (safe places, parking, hazard zones). Nothing here touches the network or the real data."""

from __future__ import annotations

import random
from datetime import datetime, timedelta

import pandas as pd
import pytest
from shapely.geometry import box

from app import geo, geodata
from app.scoring import riskmodel
from app.scoring.routing import Route

# A "hot" block near Pike Place: lots of walk-lens crime at night. Elsewhere: a little, spread out.
HOT = (47.6097, -122.3422)
WINDOW_START, WINDOW_END = datetime(2025, 11, 1), datetime(2026, 11, 1)


def _rows(seed: int = 7) -> list[dict]:
    rnd = random.Random(seed)
    rows, i = [], 0

    def add(lat, lng, when, lens, offense, located=True):
        nonlocal i
        i += 1
        rows.append({
            "offense_id": f"x{i}", "offense_at": when, "offense_day": when.date(), "offense_hour": when.hour,
            "day_of_week": when.isoweekday(), "day_name": when.strftime("%A"), "is_time_known": when.hour != 0 or when.minute != 0,
            "is_night": when.hour >= 20 or when.hour < 5, "lens": lens, "offense": offense,
            "crime_against": "PERSON", "offense_category": "VIOLENT CRIME", "neighborhood": "DOWNTOWN COMMERCIAL",
            "precinct": "West", "beat": "M1", "latitude": lat if located else None, "longitude": lng if located else None,
            "has_location": located, "is_location_redacted": not located, "report_lag_days": 1.0,
        })

    start = datetime(2024, 11, 1)
    for _ in range(1500):  # hot spot, mostly 8pm-midnight
        when = start + timedelta(days=rnd.randrange(730), hours=rnd.choice([20, 21, 22, 23, 21, 22]), minutes=rnd.randrange(1, 60))
        add(HOT[0] + rnd.uniform(-0.0006, 0.0006), HOT[1] + rnd.uniform(-0.0006, 0.0006), when, "walk",
            rnd.choice(["Robbery", "Simple Assault", "Aggravated Assault"]))
    for _ in range(3000):  # background across the city
        when = start + timedelta(days=rnd.randrange(730), hours=rnd.randrange(24), minutes=rnd.randrange(1, 60))
        lens = rnd.choice(["walk", "park", "park", "home", "other"])
        add(rnd.uniform(47.50, 47.73), rnd.uniform(-122.43, -122.25), when, lens,
            {"walk": "Simple Assault", "park": "Theft From Motor Vehicle", "home": "Burglary/Breaking & Entering",
             "other": "Shoplifting"}[lens])
    for _ in range(400):  # redacted walk-lens reports
        add(None, None, start + timedelta(days=rnd.randrange(730), hours=21), "walk", "Rape", located=False)
    return rows


@pytest.fixture(scope="session")
def exports_dir(tmp_path_factory):
    path = tmp_path_factory.mktemp("exports")
    pd.DataFrame(_rows()).to_parquet(path / "incidents.parquet")
    pd.DataFrame([{"window_start": WINDOW_START, "window_end": WINDOW_END,
                   "data_as_of": datetime(2026, 11, 27, 23, 0)}]).to_parquet(path / "analysis_window.parquet")
    return path


@pytest.fixture
def model(exports_dir, monkeypatch):
    monkeypatch.setenv("CRIMERADAR_APP_EXPORTS", str(exports_dir))
    riskmodel.reset()
    yield riskmodel.get_model()
    riskmodel.reset()


def straight_route(points, minutes, source="osrm"):
    """A route through the given (lat, lng) points taking `minutes`."""
    from app.geo import line_length
    return Route(list(points), minutes * 60, line_length(points), [{"instruction": "Head north", "distanceM": 10,
                                                                    "lat": points[0][0], "lng": points[0][1]}], source)


class FakeRouter:
    """Returns fixed routes; records calls. `safer` is what valhalla_avoiding returns."""

    def __init__(self, routes, safer=None):
        self._routes, self.safer, self.avoid_calls = routes, safer, []

    def routes(self, start, end, mode="walk"):
        return list(self._routes)

    def valhalla_avoiding(self, mode, start, end, avoid):
        self.avoid_calls.append(avoid)
        return self.safer


# ---- geodata fixtures: safe places, parking, hazard zones (written to a temporary folder) ----

CENTER = (47.6100, -122.3300)  # (lat, lng), downtown


def offset(dx_m: float, dy_m: float, origin: tuple[float, float] = CENTER) -> tuple[float, float]:
    """(lat, lng) dx_m meters east and dy_m meters north of origin."""
    x, y = geo.SEATTLE_XY.to_xy(*origin)
    return geo.SEATTLE_XY.to_latlng(x + dx_m, y + dy_m)


def place(source, ref, kind, name, dx, dy, **extra):
    lat, lng = offset(dx, dy)
    return {"source": source, "source_ref": ref, "kind": kind, "name": name, "lat": lat, "lng": lng, **extra}


PLACES = [
    place("seattle-emergency-hubs", "hub-1", "emergency_hub", "Center Emergency Hub", 0, 0, address="1 Main St"),
    place("osm", "node/1", "assembly_point", "Plaza assembly point", 100, 0),        # hidden: hub within 150 m
    place("osm", "node/2", "assembly_point", "Park assembly point", 0, 1000),        # visible
    place("seattle-police-precincts", "West", "police", "Seattle Police West Precinct", 0, 600),
    place("osm", "way/3", "police", "West Precinct (OSM)", 120, 600),                # hidden: official within 150 m
    place("osm", "node/4", "police", "Harbor patrol", -300, 600),                    # visible
    place("osm", "node/5", "social_shelter", "Night shelter", 50, 50),               # only when asked for
    place("osm", "node/6", "underground_station", "Westlake", 400, 300),
    place("osm", "node/7", "hospital", "General Hospital", 1500, 0, phone="206-555-0100"),
    place("osm", "node/8", "fire_station", "Fire Station 2", -1800, 0),
    place("osm", "node/9", "shelter", "Far shelter", 0, -5000),
    place("osm", "node/10", "community_centre", "Hill community centre", 2500, 0),
]

PARKING = [
    {"osm_ref": "way/100", "name": "Market garage", "parking": "multi-storey", "capacity": 400, "fee": "yes",
     "access": "yes", **dict(zip(("lat", "lng"), offset(200, 0)))},
    {"osm_ref": "way/101", "name": None, "parking": "surface", "capacity": None, "fee": None, "access": None,
     **dict(zip(("lat", "lng"), offset(0, 800)))},
    {"osm_ref": "node/102", "name": "Far lot", "parking": None, "capacity": 20, "fee": "no", "access": "customers",
     **dict(zip(("lat", "lng"), offset(5000, 0)))},
]


def square(dx_m: float, dy_m: float, half_m: float):
    """A square zone (shapely, lon/lat) centred dx_m east and dy_m north of CENTER."""
    (s, w), (n, e) = offset(dx_m - half_m, dy_m - half_m), offset(dx_m + half_m, dy_m + half_m)
    return box(w, s, e, n)


def zone(source, ref, hazard, kind, level, geometry, name=None):
    return {"hazard": hazard, "kind": kind, "source": source, "source_ref": ref, "name": name or f"{kind} {ref}",
            "level": level, "license": f"{source} licence", "geometry": geometry, "properties": {"ref": ref}}


ZONES = [
    zone("seattle-tsunami-cascadia", "1", "tsunami", "tsunami_inundation", "high", square(-500, 0, 300)),
    zone("seattle-tsunami-cascadia", "2", "tsunami", "tsunami_inundation", "low", square(-500, 0, 450)),
    zone("seattle-eca-liquefaction", "3", "earthquake", "liquefaction", "high", square(0, 0, 200)),
    zone("seattle-eca-potential-slides", "4", "flood", "landslide", "moderate", square(1000, 0, 150)),
    zone("fema-nfhl", "5", "flood", "flood_zone", "high", square(0, 3000, 400)),
    zone("usgs-volcano-zones", "6", "volcano", "lahar", "high", square(0, -3000, 500)),
]

SOURCES = [
    {"key": "osm", "name": "OpenStreetMap safe places", "category": "places", "url": "https://www.openstreetmap.org",
     "license": "ODbL 1.0", "attribution": geodata.OSM_ATTRIBUTION, "status": "ok", "count": 9},
    {"key": "seattle-emergency-hubs", "name": "Seattle Community Emergency Hubs", "category": "places",
     "url": "https://example.org/hubs", "license": "City of Seattle open data", "status": "ok", "count": 1,
     "attribution": "City of Seattle Open Data"},
    {"key": "osm-parking", "name": "OpenStreetMap parking lots", "category": "parking",
     "url": "https://www.openstreetmap.org", "license": "ODbL 1.0", "attribution": geodata.OSM_ATTRIBUTION,
     "status": "ok", "count": 3},
] + [{"key": s, "name": s, "category": "zones", "url": "https://example.org/" + s, "license": f"{s} licence",
      "attribution": f"{s} attribution", "status": "ok", "count": 1}
     for s in sorted({z["source"] for z in ZONES})]


@pytest.fixture
def geodata_dir(tmp_path, monkeypatch):
    """Writes the fixture files with the build scripts' writers and points app.geodata at them."""
    from scripts import build_hazard_zones
    from scripts.common import update_sources, write_footprints, write_parking, write_places, write_zones

    write_places(PLACES, tmp_path)
    write_parking(PARKING, tmp_path)
    write_zones(ZONES, tmp_path)
    write_footprints(build_hazard_zones.footprints(ZONES), tmp_path)
    update_sources(SOURCES, tmp_path)
    monkeypatch.setenv("CRIMERADAR_BACKEND_DATA", str(tmp_path))
    geodata.reload()
    yield tmp_path
    geodata.reload()


@pytest.fixture
def empty_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CRIMERADAR_BACKEND_DATA", str(tmp_path / "missing"))
    geodata.reload()
    yield tmp_path
    geodata.reload()
