"""Disaster simulator (POST /api/simulate, GET /api/simulate/presets), offline.

Safe places and hazard zones come from the small geodata fixtures around CENTER (downtown); routing
uses fake routers; terrain is a synthetic slope. Nothing leaves the machine."""

from __future__ import annotations

import builtins
import logging
import math
import re
import struct
import zlib

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import LineString, shape

from app import geo
from app.main import app
from app.routers import simulate as sim_router
from app.scoring.routing import Route
from app.simulation import geometry, models, presets, routing, terrain

from .conftest import CENTER, FakeRouter, offset, straight_route

DOWNTOWN = {"lat": CENTER[0], "lng": CENTER[1]}
UNDERGROUND = {"bomb_shelter", "bunker", "underground_station"}


def pt(dx: float, dy: float) -> dict:
    lat, lng = offset(dx, dy)
    return {"lat": lat, "lng": lng}


# ---- fakes ----

def line_points(a, b, n=20):
    """(lat, lng) points from a to b."""
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]


class StraightRouter:
    """Answers every request with a straight line; records the calls (the shared Router's interface)."""

    def __init__(self, osrm_ok=True, safer_ok=True):
        self.osrm_ok, self.safer_ok = osrm_ok, safer_ok
        self.route_calls: list[str] = []
        self.avoid_calls: list[list] = []

    def routes(self, start, end, mode="walk"):
        self.route_calls.append(mode)
        if not self.osrm_ok:
            from app.scoring.routing import RoutingError
            raise RoutingError("down")
        pts = line_points(start, end)
        return [Route(pts, geo.line_length(pts) / 1.3, geo.line_length(pts),
                      [{"instruction": "Head north", "distanceM": 10, "lat": start[0], "lng": start[1]}], "osrm")]

    def valhalla_avoiding(self, mode, start, end, avoid):
        self.avoid_calls.append(avoid)
        if not self.safer_ok:
            return None
        pts = line_points(start, end)
        return Route(pts, geo.line_length(pts) / 1.3, geo.line_length(pts), [], "valhalla-safer")


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    terrain.reset()
    models._zone_cache.clear()
    yield
    terrain.reset()
    models._zone_cache.clear()


@pytest.fixture
def router(monkeypatch):
    r = StraightRouter()
    monkeypatch.setattr(routing, "get_router", lambda: r)
    return r


@pytest.fixture
def slope(monkeypatch):
    """Synthetic terrain: sea level 1 km west of CENTER, rising 20 m per km to the east; sea west of that."""
    elev, water = {}, set()
    for c in terrain.all_cells():
        x, _ = geo.SEATTLE_XY.to_xy(*terrain.cell_center(c))
        x0, _ = geo.SEATTLE_XY.to_xy(*CENTER)
        elev[c] = round((x - x0 + 1000) / 50, 1)
        if elev[c] < -2:
            water.add(c)
    monkeypatch.setattr(terrain, "terrain", lambda fetch=True: (elev, water))
    return elev


@pytest.fixture
def client():
    return TestClient(app)


def simulate(client, hazard, origin, event, size=None, params=None, mode="walk"):
    body = {"hazard": hazard, "origin": origin, "event": {**event, **({"size": size} if size is not None else {})},
            "mode": mode}
    if params:
        body["event"]["params"] = params
    return client.post("/api/simulate", json=body)


def zone(data, level):
    gj = next((f["geometry"] for f in data["affected"]["features"] if f["properties"]["level"] == level), None)
    return shape(gj) if gj else None


def inside(geom, p) -> bool:
    return geometry.contains(geom, p["lat"], p["lng"])


def elev_at(slope, p) -> float:
    return slope[terrain.cell_at(p["lat"], p["lng"])]


# ---- scenarios ----

def test_api_simulate_earthquake_goes_to_open_ground(client, router, geodata_dir):
    r = simulate(client, "earthquake", DOWNTOWN, DOWNTOWN, size=5.0)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    d = r.json()
    assert d["scenario"]["simulated"] is True and "SIMULATION" in d["disclaimer"]
    severe = zone(d, "severe")
    assert severe is not None and inside(severe, DOWNTOWN)
    assert d["userStatus"] == "inside_severe" and d["action"] == "move_to_open_ground"
    assert "Drop" in d["guidance"][0]
    dest = d["destination"]["place"]
    assert dest["name"] == "Park assembly point" and not inside(severe, dest)
    assert set(dest) >= {"id", "name", "kind", "kindLabel", "lat", "lng", "distanceM", "address", "phone",
                         "openingHours", "source"}
    assert "Liquefaction" in d["scenario"]["model"]
    route = d["route"]
    assert route["engine"] == "osrm" and route["geometry"]["type"] == "LineString"
    assert route["distanceM"] > 0 and route["steps"] and route["avoidsDanger"]
    assert re.fullmatch(r"Head (north|northeast|east|southeast|south|southwest|west|northwest) · .+ · \d+ min",
                        route["nav"]["summary"])
    assert route["nav"]["headingLabel"] == "north"
    assert d["cells"]["severe"] and all(isinstance(c, int) for c in d["cells"]["severe"])
    assert not set(d["cells"]["severe"]) & set(d["cells"]["moderate"])
    assert any("Arrive at" in t["label"] for t in d["timeline"])
    assert [t["tMinutes"] for t in d["timeline"]] == sorted(t["tMinutes"] for t in d["timeline"])
    assert d["share"]["hash"].startswith("h=earthquake&o=")
    assert "OpenStreetMap" in " ".join(d["scenario"]["sources"])
    # The user starts inside the severe zone: no exclusion polygon.
    assert router.avoid_calls == [] and router.route_calls == ["walk"]


def test_api_simulate_air_raid_goes_underground(client, router, geodata_dir):
    r = simulate(client, "conflict", DOWNTOWN, pt(-200, 0), size=300)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["userStatus"] == "inside_severe" and d["action"] == "go_underground"
    place = d["destination"]["place"]
    assert place["kind"] in UNDERGROUND and place["name"] == "Westlake"
    assert not inside(zone(d, "severe"), place)
    assert "Underground" in d["destination"]["reason"]


def test_api_simulate_small_severe_zone_is_excluded_from_routing(client, router, geodata_dir):
    r = simulate(client, "conflict", pt(0, 1500), pt(-200, 0), size=300)
    assert r.status_code == 200, r.text
    assert r.json()["userStatus"] == "outside"
    assert len(router.avoid_calls) == 1
    rings = router.avoid_calls[0]
    assert rings and rings[0][0] == rings[0][-1]  # closed ring of (lat, lng)
    assert 47 < rings[0][0][0] < 48 and -123 < rings[0][0][1] < -122
    assert sum(routing.ring_circumference(ring) for ring in rings) <= routing.MAX_EXCLUDE_CIRCUMFERENCE_M
    assert r.json()["route"]["candidates"] == 2


def test_api_simulate_large_severe_zone_is_not_excluded(client, router, geodata_dir):
    r = simulate(client, "earthquake", pt(0, 1000), pt(-5000, 0), size=6.8)
    assert r.status_code == 200, r.text
    assert r.json()["userStatus"] == "inside_moderate"
    assert router.avoid_calls == []  # a 20 km ring is too big for the public Valhalla server


def test_api_simulate_tsunami_goes_to_high_ground(client, router, geodata_dir, slope):
    origin = pt(-500, 0)
    r = simulate(client, "tsunami", origin, pt(-800, 0), size=15000, params={"scenario": "cascadia"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["userStatus"] == "inside_severe" and d["action"] == "go_to_high_ground"
    dest = d["destination"].get("place") or d["destination"]["area"]
    assert elev_at(slope, dest) > elev_at(slope, origin) + 5
    assert d["scenario"]["details"]["firstWaveMin"] == 90
    assert len(d["growth"]) >= 2
    sources = " ".join(d["scenario"]["sources"])
    assert "Washington Geological Survey" in sources and "Terrain" in sources
    assert "low ground" in d["scenario"]["model"]


def test_api_simulate_seattle_fault_tsunami_warns_about_the_first_wave(client, router, geodata_dir, slope):
    # The fixtures only have Cascadia polygons: the Seattle Fault run falls back to low ground.
    r = simulate(client, "tsunami", pt(-800, 0), pt(-800, 0), size=15000, params={"scenario": "seattle_fault"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["scenario"]["details"]["firstWaveMin"] == 3
    assert "Low ground within" in d["scenario"]["model"]
    assert d["userStatus"] == "inside_severe"
    assert "first wave may arrive" in d["guidance"][0]


def test_api_simulate_tsunami_without_data_uses_rings(client, router, empty_data_dir):
    r = simulate(client, "tsunami", DOWNTOWN, pt(-1000, 0), size=8000)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["scenario"]["model"].startswith("No terrain or inundation data")
    assert d["destination"] is None and d["route"] is None  # no places, no terrain
    assert d["guidance"] and d["timeline"]


def test_api_simulate_flood_uses_terrain(client, router, geodata_dir, slope):
    origin = pt(-450, 0)
    r = simulate(client, "flood", origin, pt(-500, 0), size=3000, params={"depthM": 4})
    assert r.status_code == 200, r.text
    d = r.json()
    assert "Terrain" in " ".join(d["scenario"]["sources"])
    assert d["userStatus"] == "inside_severe" and d["action"] == "go_to_high_ground"
    dest = d["destination"].get("place") or d["destination"]["area"]
    assert elev_at(slope, dest) > elev_at(slope, origin)
    assert any("flood water" in s for s in d["guidance"])


def test_api_simulate_wildfire_destination_is_not_downwind(client, router, geodata_dir):
    event = pt(-1000, 0)
    r = simulate(client, "wildfire", pt(-900, -100), event, size=400, params={"windDeg": 250, "windKmh": 30})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["action"] == "evacuate"
    dest = d["destination"].get("place") or d["destination"]["area"]
    toward = geometry.bearing(event["lat"], event["lng"], dest["lat"], dest["lng"])
    assert geometry.angle_diff(toward, 70) >= 50
    assert [gr["tMinutes"] for gr in d["growth"]] == [0, 15, 30, 60]
    assert d["share"]["hash"].endswith("&wd=250&wk=30")


def test_api_simulate_hazmat_shelters_in_place_in_moderate_zone(client, router, geodata_dir):
    downwind = geometry.move(CENTER[0], CENTER[1], 20, 3500)  # wind from 200 deg blows toward 20 deg
    r = simulate(client, "hazmat", {"lat": downwind[0], "lng": downwind[1]}, DOWNTOWN, size=400,
                 params={"windDeg": 200, "windKmh": 15})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["userStatus"] == "inside_moderate" and d["action"] == "shelter_in_place"
    assert any("If you are told to evacuate" in s for s in d["guidance"])


@pytest.mark.parametrize("hazard", ["storm", "heat", "winter", "air_quality", "volcano", "crime", "other"])
def test_api_simulate_every_other_hazard_runs(client, router, geodata_dir, hazard):
    r = simulate(client, hazard, DOWNTOWN, pt(200, 200), params={"windDeg": 180, "windKmh": 20})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["affected"]["features"] and d["guidance"] and d["timeline"]
    assert d["userStatus"] in ("inside_severe", "inside_moderate", "outside")


def test_api_simulate_volcano_adds_lahar_zones(client, router, geodata_dir):
    r = simulate(client, "volcano", DOWNTOWN, pt(0, -2000), size=500)
    assert r.status_code == 200, r.text
    d = r.json()
    assert "lahar" in " ".join(d["scenario"]["sources"]).lower()
    assert inside(zone(d, "severe"), pt(0, -3000))  # the fixture lahar square


# ---- routing choice and fallbacks ----

def test_api_simulate_route_with_least_danger_wins(client, monkeypatch, geodata_dir):
    event = offset(0, 0)
    origin = offset(-1000, 0)
    dest = offset(400, 300)
    shortcut = straight_route([origin, event, dest], 15)
    detour = straight_route([origin, offset(-1000, 1200), offset(400, 1200), dest], 30, source="osrm-via")
    fake = FakeRouter([shortcut, detour])
    monkeypatch.setattr(routing, "get_router", lambda: fake)
    r = simulate(client, "conflict", {"lat": origin[0], "lng": origin[1]}, {"lat": event[0], "lng": event[1]}, size=300)
    assert r.status_code == 200, r.text
    route = r.json()["route"]
    assert route["candidates"] == 2 and route["source"] == "osrm-via"
    assert route["dangerM"]["severe"] == 0 and route["avoidsDanger"]
    assert fake.avoid_calls  # the severe zone was offered to Valhalla too


def test_api_simulate_valhalla_route_when_osrm_is_down(client, monkeypatch, geodata_dir):
    r_ = StraightRouter(osrm_ok=False)
    monkeypatch.setattr(routing, "get_router", lambda: r_)
    r = simulate(client, "conflict", pt(0, 1500), pt(-200, 0), size=300, mode="drive")
    assert r.status_code == 200, r.text
    assert r.json()["route"]["engine"] == "valhalla"
    assert r_.route_calls == ["car"]


def test_api_simulate_straight_line_when_no_router_answers(client, geodata_dir):
    # Offline mode (every test): the real shared Router refuses to call the network.
    r = simulate(client, "conflict", DOWNTOWN, pt(-200, 0), size=300)
    assert r.status_code == 200, r.text
    route = r.json()["route"]
    assert route["engine"] == "straight_line" and len(route["geometry"]["coordinates"]) == 2


# ---- validation and privacy ----

@pytest.mark.parametrize("body, message", [
    ({"hazard": "meteor"}, "unknown hazard"),
    ({"origin": {"lat": 40.71, "lng": -74.0}}, "Seattle"),
    ({"event": {"lat": 47.61, "lng": -125.0}}, "Seattle"),
    ({"event": {"lat": 47.61, "lng": -122.33, "size": 12}}, "magnitude"),
    ({"hazard": "wildfire", "event": {"lat": 47.61, "lng": -122.33, "size": 5}}, "radius"),
])
def test_api_simulate_bad_requests(client, router, empty_data_dir, body, message):
    base = {"hazard": "earthquake", "origin": DOWNTOWN, "event": {"lat": 47.6, "lng": -122.34}, "mode": "walk"}
    r = client.post("/api/simulate", json={**base, **body})
    assert r.status_code == 422
    assert message in r.json()["detail"]


@pytest.mark.parametrize("patch", [
    {"mode": "fly"}, {"extra": 1}, {"event": {"lat": 47.6, "lng": -122.34, "params": {"windDeg": 400}}},
    {"event": {"lat": 47.6, "lng": -122.34, "params": {"name": "x"}}}, {"origin": {"lat": 95, "lng": 0}},
])
def test_api_simulate_schema_errors(client, router, empty_data_dir, patch):
    base = {"hazard": "earthquake", "origin": DOWNTOWN, "event": {"lat": 47.6, "lng": -122.34}}
    assert client.post("/api/simulate", json={**base, **patch}).status_code == 422


def test_api_simulate_coordinates_are_not_logged(client, router, geodata_dir, caplog):
    caplog.set_level(logging.DEBUG)
    simulate(client, "conflict", {"lat": 47.61234, "lng": -122.33456}, pt(-200, 0))
    assert "47.61234" not in caplog.text and "122.33456" not in caplog.text


def test_api_simulate_point_inputs_are_post_only(client):
    assert client.get("/api/simulate").status_code == 405


# ---- presets and share links ----

def test_api_simulate_presets(client, router, geodata_dir):
    r = client.get("/api/simulate/presets")
    assert r.status_code == 200 and "max-age" in r.headers["cache-control"]
    body = r.json()
    assert [h["key"] for h in body["hazards"]] == list(models.DEFAULT_SIZE)
    assert {p["id"] for p in body["presets"]} == {"quake", "tsunami", "fire", "hazmat", "raid", "flood"}
    tsunami = next(p for p in body["presets"] if p["id"] == "tsunami")
    assert tsunami["hash"] == "h=tsunami&o=47.5868,-122.34&e=47.605,-122.375&s=15000&m=walk&sc=cascadia"
    for p in body["presets"]:
        res = client.post("/api/simulate", json=p["request"])
        assert res.status_code == 200, (p["id"], res.text)
        assert res.json()["share"]["hash"] == p["hash"]


def test_api_simulate_share_hash_keys():
    h = presets.share_hash("flood", (47.545, -122.32), (47.535, -122.315), 3000.0, {}, "drive")
    assert h == "h=flood&o=47.545,-122.32&e=47.535,-122.315&s=3000&m=drive&d=3"
    h = presets.share_hash("earthquake", (47.6, -122.3), (47.58812345, -122.345), 6.8, {}, "walk")
    assert h == "h=earthquake&o=47.6,-122.3&e=47.58812,-122.345&s=6.8&m=walk"


# ---- units ----

def test_api_simulate_shapes():
    c = geometry.circle(47.6, -122.33, 1000)
    ring = list(c.exterior.coords)
    assert ring[0] == ring[-1]
    assert all(abs(geometry.meters(47.6, -122.33, p[1], p[0]) - 1000) < 5 for p in ring)
    assert abs(geometry.to_xy(c).area - math.pi * 1000 ** 2) / (math.pi * 1000 ** 2) < 0.01
    e = geometry.ellipse(47.6, -122.33, 2000, 500, 90, center_offset_m=1000)  # pointing east
    minx, _, maxx, _ = e.bounds
    assert maxx > -122.33 + 0.035 and minx > -122.33 - 0.02
    p = geometry.plume(47.6, -122.33, 300, 4000, 900, 0)  # pointing north
    _, miny, _, maxy = p.bounds
    assert maxy > 47.6 + 0.035 and miny < 47.6


def test_api_simulate_length_inside_and_nav():
    zone_ = geometry.circle(47.61, -122.33, 500)
    west, east = geometry.move(47.61, -122.33, 270, 1000), geometry.move(47.61, -122.33, 90, 1000)
    across = LineString([(west[1], west[0]), (east[1], east[0])])
    length, parts = geometry.length_inside(across, zone_)
    assert abs(length - 1000) < 15 and parts == 1
    nav = sim_router.nav_summary([[west[1], west[0]], [east[1], east[0]]], 2000, 1500)
    assert nav["headingLabel"] == "east" and nav["summary"] == "Head east · 2.0 km · 25 min"


def test_api_simulate_grid_helpers():
    assert terrain.cell_at(*terrain.cell_center(4321)) == 4321
    assert terrain.cell_at(10, 10) is None
    assert models.near_cells([100, 105, 900], [101], rows=1, cols=1) == [100]
    assert math.isclose(geometry.angle_diff(350, 10), 20)
    square = models.cells_geom([4321, 4322])
    assert models.cells_in(square) == [4321, 4322]


def _png(width: int, height: int, pixel) -> bytes:
    """An RGB PNG; pixel(x, y) -> (r, g, b). Rows use filters 0 and 2 to exercise the decoder."""
    rows = [bytes(v for x in range(width) for v in pixel(x, y)) for y in range(height)]
    raw = b"".join((b"\x00" + rows[y]) if y % 2 == 0 else
                   (b"\x02" + bytes((a - b) & 0xFF for a, b in zip(rows[y], rows[y - 1]))) for y in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _terrarium(m: float) -> tuple[int, int, int]:
    v = m + 32768
    r, rest = divmod(v, 256)
    g = int(rest)
    return int(r), g, int(round((rest - g) * 256))


def test_api_simulate_png_decoder_without_pillow(monkeypatch):
    real_import = builtins.__import__

    def no_pil(name, *args, **kwargs):
        if name == "PIL":
            raise ImportError
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_pil)
    png = _png(3, 2, lambda x, y: _terrarium(10.5) if y else (128, 0, 0))
    w, h, bpp, out = terrain.decode_png(png)
    assert (w, h, bpp) == (3, 2, 3)
    r, g, b = out[1][0:3]
    assert r * 256 + g + b / 256 - 32768 == 10.5


def test_api_simulate_terrain_fetch_cache_and_offline(monkeypatch, tmp_path):
    monkeypatch.setenv("CRIMERADAR_BACKEND_DATA", str(tmp_path))
    land = _png(256, 256, lambda x, y: _terrarium(20 + x * 0.1))   # sloping land
    lake = _png(256, 256, lambda x, y: _terrarium(5.0))            # hydro-flattened lake
    calls = []

    def fetch(z, x, y):
        calls.append((z, x, y))
        return lake if x == 656 and y == 1430 else land

    monkeypatch.setattr(terrain, "fetch_tile", fetch)
    # Offline (every test) and no cache: nothing is fetched.
    assert terrain.terrain() is None and calls == []

    monkeypatch.setenv("CRIMERADAR_OFFLINE", "0")
    elev, water = terrain.terrain()
    assert len(elev) == len(terrain.all_cells()) and 15 <= len(calls) <= 30
    assert water and all(elev[c] == 5.0 for c in water)
    land_cells = [v for c, v in elev.items() if c not in water]
    assert all(v <= 46 for v in land_cells) and sum(v >= 20 for v in land_cells) > 0.5 * len(elev)
    assert (tmp_path / terrain.CACHE_NAME).exists()

    # The cache answers after a restart, even offline.
    monkeypatch.setenv("CRIMERADAR_OFFLINE", "1")
    terrain.reset()
    calls.clear()
    elev2, water2 = terrain.terrain()
    assert calls == [] and elev2 == elev and water2 == water


def test_api_simulate_terrain_failure_is_remembered(monkeypatch, tmp_path):
    monkeypatch.setenv("CRIMERADAR_BACKEND_DATA", str(tmp_path))
    monkeypatch.setenv("CRIMERADAR_OFFLINE", "0")
    calls = []

    def broken(z, x, y):
        calls.append(1)
        raise OSError("no network")

    monkeypatch.setattr(terrain, "fetch_tile", broken)
    assert terrain.terrain() is None and terrain.terrain() is None
    assert len(calls) == 1  # retried only after RETRY_AFTER_S


def test_terrain_uses_the_built_outlook_grid_before_downloading(monkeypatch, tmp_path):
    from app import grid_terrain
    from app.simulation import terrain
    monkeypatch.setenv("CRIMERADAR_BACKEND_DATA", str(tmp_path))
    monkeypatch.setattr(grid_terrain, "elevations", lambda: {6040: 12.5, 6041: 3.0})
    monkeypatch.setattr(grid_terrain, "water_cells", lambda min_share=0.5: {6042})
    monkeypatch.setattr(terrain, "fetch_terrain", lambda: (_ for _ in ()).throw(AssertionError("no download")))
    terrain.reset()
    try:
        assert terrain.terrain() == ({6040: 12.5, 6041: 3.0}, {6042})
    finally:
        terrain.reset()
