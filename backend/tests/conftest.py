"""Small geodata fixtures (safe places, parking, hazard zones) written to a temporary folder.

Nothing here touches the network or the real data folder.
"""

from __future__ import annotations

import pytest
from shapely.geometry import box

from app import geo, geodata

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
