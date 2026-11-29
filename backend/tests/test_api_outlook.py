"""Hazard outlook: source parsers on saved payloads, exposure scoring and the grid build (synthetic
terrain), the in-memory store and refresher (mocked HTTP), and the outlook API. Nothing here touches
the network.

Fixtures in tests/fixtures/outlook/ were saved from the live sources on 2026-11-20; the EONET and GDACS
ones have coordinates and dates adapted so every rule is exercised.
"""

from __future__ import annotations

import asyncio
import copy
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Point, box

from app import geodata, grid_terrain, outlook_feeds, outlook_store
from app import hazard_exposure as hx
from app import outlook_sources as src
from app.hazard_taxonomy import HAZARDS
from app.main import app
from app.outlook_store import OutlookStore
from app.scoring.riskmodel import GRID

from .conftest import CENTER, PARKING, PLACES, SOURCES, ZONES, offset

FIX = Path(__file__).resolve().parent / "fixtures" / "outlook"
NOW = datetime(2026, 11, 20, 3, 0, tzinfo=timezone.utc)
BBOX = (-122.46, 47.48, -122.22, 47.75)


def fixture(name: str):
    return json.loads((FIX / name).read_text())


def assert_item(it: dict):
    assert it["hazard"] in HAZARDS
    assert it["level"] in ("watch", "likely", "imminent")
    assert it["confidence"] in ("low", "medium", "high")
    assert it["valid_to"] > it["valid_from"] or it["valid_to"] >= NOW
    assert it["sources"] and all(s["url"].startswith("http") for s in it["sources"])
    assert it["geometry"]["type"] in ("Polygon", "MultiPolygon")
    assert it["id"].startswith(it["source"] + ":")


# ---- parsers ----------------------------------------------------------------------

def test_eonet_rules():
    items = {it["id"]: it for it in src.parse_eonet(fixture("eonet.json"), BBOX, NOW)}
    for it in items.values():
        assert_item(it)
    assert items["nasa-eonet:EONET_T1"]["level"] == "watch"          # wildfire ~15 km away
    assert items["nasa-eonet:EONET_T6"]["level"] == "imminent"       # wildfire inside the area
    assert items["nasa-eonet:EONET_T4"]["hazard"] == "volcano"       # Rainier, ~90 km: ash possible
    assert "nasa-eonet:EONET_T2" not in items                        # prescribed fire skipped
    assert "nasa-eonet:EONET_T3" not in items                        # too far
    assert "nasa-eonet:EONET_T5" not in items                        # stale (August)


def test_gdacs_keeps_only_near_events():
    items = src.parse_gdacs(fixture("gdacs.json"), BBOX, NOW)
    assert [it["id"] for it in items] == ["gdacs:FL999001"]
    assert items[0]["hazard"] == "flood" and items[0]["level"] == "watch"


def test_nws_watches_and_future_alerts():
    items = src.parse_nws_alerts(fixture("nws_alerts.json"), BBOX, NOW)
    by_event = {it["title"]: it for it in items}
    for it in items:
        assert_item(it)
    assert by_event["Flood Watch"]["level"] == "watch" and by_event["Flood Watch"]["hazard"] == "flood"
    assert by_event["Wind Advisory"]["level"] == "likely" and by_event["Wind Advisory"]["hazard"] == "storm"
    assert by_event["Winter Storm Warning"]["level"] == "imminent"
    assert "Small Craft Advisory" not in by_event                    # marine zones only
    assert len([t for t in by_event if t == "Flood Warning"]) == 1   # the Immediate one is left to the alerts feed
    assert by_event["Flood Watch"]["affected_zones"]                 # no polygon: zone geometries fetched later
    assert by_event["Flood Warning"]["affected_zones"] == []         # has its own polygon


def test_nws_level_rules():
    soon, later = NOW + timedelta(hours=2), NOW + timedelta(hours=30)
    assert src.nws_level("Flood Watch", "Future", later, NOW) == "watch"
    assert src.nws_level("Heat Advisory", "Expected", later, NOW) == "likely"
    assert src.nws_level("High Wind Warning", "Expected", soon, NOW) == "imminent"
    assert src.nws_level("High Wind Warning", "Future", later, NOW) == "likely"
    assert src.nws_level("Tornado Warning", "Immediate", soon, NOW) is None


def test_nwps_flood_stage_rules():
    gauge, flow = fixture("nwps_gauge.json"), fixture("nwps_stageflow.json")
    assert src.flood_categories(gauge) == {"major": 16.0, "moderate": 14.5, "minor": 13.0, "action": 10.4}
    assert src.parse_nwps(gauge, flow, NOW) == []                    # 8.6 ft, well below action stage
    rising = copy.deepcopy(flow)
    for i, d in enumerate(rising["forecast"]["data"]):
        d["primary"] = 9.0 + i * 0.4                                  # crosses 13 ft after ~60 h
    items = src.parse_nwps(gauge, rising, NOW)
    assert len(items) == 1 and items[0]["level"] == "likely" and items[0]["zones"] == ["flood_zone"]
    assert "Flood stage (minor) is 13.0 ft" in items[0]["summary"]
    flooding = copy.deepcopy(flow)
    flooding["observed"]["data"][-1]["primary"] = 14.8
    assert src.parse_nwps(gauge, flooding, NOW)[0]["level"] == "imminent"


def _meteo(mutate) -> list[dict]:
    points = copy.deepcopy(fixture("open_meteo.json"))
    for p in points:
        h = p["hourly"]
        times = src._hours(h)
        for i, t in enumerate(times):
            if NOW <= t <= NOW + timedelta(hours=72):
                mutate(h, i, t)
    return points


BOXES = [(-122.46, 47.48, -122.34, 47.615), (-122.34, 47.615, -122.22, 47.75)]


def test_open_meteo_quiet_weather_gives_nothing():
    assert src.parse_open_meteo(fixture("open_meteo.json"), BOXES, BBOX, NOW) == []


def test_open_meteo_heat_and_wind_thresholds():
    def hot_windy(h, i, t):
        if t == NOW + timedelta(hours=20):
            h["apparent_temperature"][i] = 96.0
            h["wind_gusts_10m"][i] = 61.0
    items = {it["id"]: it for it in src.parse_open_meteo(_meteo(hot_windy), BOXES, BBOX, NOW)}
    assert items["open-meteo:heat"]["level"] == "watch" and items["open-meteo:heat"]["confidence"] == "low"
    assert items["open-meteo:wind"]["level"] == "likely"             # 58+ mph gusts: High Wind Warning criteria
    assert items["open-meteo:wind"]["hazard"] == "storm"


def test_landslide_threshold():
    def soaking(h, i, t):
        h["precipitation"][i] = 1.0                                   # 24 mm/day for three days
    items = {it["id"]: it for it in src.parse_open_meteo(_meteo(soaking), BOXES, BBOX, NOW)}
    slide = items["open-meteo:landslide"]
    assert slide["hazard"] == "flood" and slide["zones"] == ["landslide"]
    assert slide["level"] == "watch"                                  # cumulative threshold only
    assert "P3 >= 3.5 - 0.67 x P15" in slide["summary"]


def test_landslide_check_math():
    start = NOW - timedelta(hours=18 * 24)
    times = [start + timedelta(hours=i) for i in range(21 * 24)]
    dry = [0.0] * len(times)
    assert src.landslide_check(times, dry, NOW) is None
    burst = dry.copy()
    k = times.index(NOW + timedelta(hours=10))
    for i in range(k - 5, k + 1):
        burst[i] = 20.0                                               # 120 mm in 6 h
    res = src.landslide_check(times, burst, NOW)
    assert res["level"] == "likely" and res["id_hours"] is not None


def test_air_quality_categories():
    assert src.parse_air_quality([fixture("open_meteo_air.json")], [BBOX], NOW) == []
    smoky = copy.deepcopy(fixture("open_meteo_air.json"))
    smoky["hourly"]["pm2_5"] = [60.0] * len(smoky["hourly"]["pm2_5"])
    items = src.parse_air_quality([smoky], [BBOX], datetime(2026, 11, 20, 0, 0, tzinfo=timezone.utc))
    assert items[0]["level"] == "likely" and "Unhealthy" in items[0]["title"]
    assert src.pm25_category(9.0) == "Good" and src.pm25_category(35.5) == "Unhealthy for Sensitive Groups"


def test_spc_and_ero():
    assert src.parse_spc(fixture("spc_day1.json"), 1, NOW) == []     # general thunder only
    slight = copy.deepcopy(fixture("spc_day1.json"))
    slight["features"][0]["properties"].update({"LABEL": "SLGT", "LABEL2": "Slight Risk"})
    assert src.parse_spc(slight, 1, NOW)[0]["level"] == "watch"
    ero = src.parse_ero(fixture("ero_day1.json"), 1, NOW)
    assert {it["id"].split("-")[-1] for it in ero} == {"marginal", "slight", "moderate", "high"}
    best = src.most_serious_per_group(ero)
    assert [it["id"] for it in best] == ["noaa-wpc-ero:day1-high"] and best[0]["level"] == "likely"


def test_tsunami_feed():
    entries = src.parse_tsunami_atom((FIX / "tsunami_paaq.xml").read_bytes())
    assert entries[0]["category"] == "Information" and entries[0]["no_threat"]
    assert src.tsunami_items(entries, {e["id"]: True for e in entries}, BBOX, NOW) == []
    warning = dict(entries[0], category="Warning", no_threat=False, updated=NOW - timedelta(minutes=10))
    items = src.tsunami_items([warning], {warning["id"]: True}, BBOX, NOW)
    assert items[0]["level"] == "imminent" and items[0]["zones"] == ["tsunami_inundation"]
    assert src.tsunami_items([warning], {warning["id"]: False}, BBOX, NOW) == []
    cap = "<alert><info><area><areaDesc>Coastal areas of Washington and Puget Sound</areaDesc></area></info></alert>"
    assert src.cap_mentions_region(cap)
    assert not src.cap_mentions_region("<alert><area><areaDesc>Kodiak Island, Alaska</areaDesc></area></alert>")


def test_earthquakes_are_never_forecast():
    assert src.parse_usgs_quakes(fixture("usgs_quakes.json"), BBOX, NOW) == []   # all far away
    near = copy.deepcopy(fixture("usgs_quakes.json"))
    f = near["features"][0]
    f["geometry"]["coordinates"][:2] = [-122.5, 47.4]
    f["properties"].update({"mag": 5.4, "time": int((NOW - timedelta(hours=6)).timestamp() * 1000)})
    items = src.parse_usgs_quakes(near, BBOX, NOW)
    assert len(items) == 1 and items[0]["level"] == "watch"
    assert "cannot be predicted" in items[0]["summary"] and "Aftershocks possible" in items[0]["title"]
    small = copy.deepcopy(near)
    small["features"][0]["properties"]["mag"] = 4.2
    assert src.parse_usgs_quakes(small, BBOX, NOW) == []


# ---- exposure scoring ---------------------------------------------------------------

def test_zone_factor_is_cumulative_and_capped():
    assert hx.zone_factor(1, 1, 1) == 1
    assert hx.zone_factor(0, 0, 0) == 0
    assert hx.zone_factor(0, 1, 1) == pytest.approx(0.6)
    assert hx.zone_factor(0, 0, 1) == pytest.approx(0.3)
    assert hx.zone_factor(0.5, 0.5, 1) == pytest.approx(0.5 + 0.3 * 0.5)


def test_exposure_formula():
    worst = hx.exposure("tsunami", 1, 1, 1, elev_m=0, slope_deg=0, zone_dist_m=0, place_dist_m=5000)
    assert worst["score"] == 100 and worst["level"] == "high"
    clear = hx.exposure("tsunami", 0, 0, 0, elev_m=2, slope_deg=0, zone_dist_m=5000, place_dist_m=5000)
    assert clear["score"] == 0 and clear["level"] == "low"     # low ground far from any zone does not count
    edge = hx.exposure("tsunami", 0, 0, 0, elev_m=2, slope_deg=0, zone_dist_m=200, place_dist_m=0)
    assert edge["factors"]["lowland"] == pytest.approx(0.9) and edge["score"] == round(100 * 0.25 * 0.9 * 0.85)
    steep = hx.exposure("earthquake", 0, 0, 0, elev_m=80, slope_deg=30, zone_dist_m=None, place_dist_m=0)
    assert steep["factors"]["slope"] == 1 and steep["score"] == round(100 * 0.25 * 0.85)
    near_shelter = hx.exposure("flood", 1, 1, 1, elev_m=0, slope_deg=0, zone_dist_m=0, place_dist_m=0)
    assert near_shelter["score"] == 85 and set(near_shelter["factors"]) >= {"zone", "terrain", "access"}


def test_factor_shapes():
    assert hx.lowland_factor(0) == 1 and hx.lowland_factor(25) == 0 and hx.lowland_factor(None) == 0
    assert hx.slope_factor(5) == 0 and hx.slope_factor(20) == pytest.approx(0.5)
    assert hx.zone_gate(400) == 1 and hx.zone_gate(750) == pytest.approx(0.5) and hx.zone_gate(None) == 0
    assert hx.access_factor(1500) == pytest.approx(0.5) and hx.access_factor(None) == 1
    assert [hx.level_for(s) for s in (0, 19, 20, 49, 50, 100)] == ["low", "low", "moderate", "moderate", "high", "high"]




# ---- terrain ---------------------------------------------------------------------------------

def terrarium_rgb(elev: np.ndarray) -> np.ndarray:
    v = elev + 32768.0
    r = np.floor(v / 256)
    g = np.floor(v) - r * 256
    b = np.round((v - np.floor(v)) * 256)
    return np.stack([r, g, b], axis=-1).astype(np.uint8)


def test_decode_terrarium_round_trip():
    elev = np.array([[0.0, 100.5], [-10.25, 4392.0]])
    assert np.allclose(grid_terrain.decode_terrarium(terrarium_rgb(elev)), elev, atol=1 / 256)


def test_tile_maths():
    x, y = grid_terrain.tile_xy(0.0, 0.0, 1)
    assert (x, y) == (1.0, 1.0)
    x0, y0, x1, y1 = grid_terrain.tile_range(BBOX, 13)
    assert x1 >= x0 and y1 >= y0 and (x1 - x0 + 1) * (y1 - y0 + 1) < 80


def test_cell_terrain_water_and_slope():
    z = 13
    x0, y0, x1, y1 = grid_terrain.tile_range((-122.34, 47.60, -122.32, 47.62), z)
    h, w = (y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256
    elev = np.tile(10.0 + 0.5 * np.arange(w), (h, 1))     # a plane rising 0.5 m per pixel to the east
    elev[:, : w // 3] = 0.0                                 # sea in the western third
    stats = grid_terrain.cell_terrain(elev, x0, y0, z)
    ws, med, slope = stats["water_share"], stats["elev_median"], stats["slope_p90"]
    assert (ws == 1).any() and np.isnan(med[ws == 1]).all()
    land = ws == 0
    assert land.sum() > 10
    pixel_m = 156543.03392 * np.cos(np.radians(47.61)) / 2 ** z
    assert np.allclose(slope[land], np.degrees(np.arctan(0.5 / pixel_m)), atol=0.1)
    # The median of a cell is the plane's height at about the cell centre.
    cell = int(stats["cell_id"][land][0])
    lat, lng = GRID.center(cell)
    px = (grid_terrain.tile_xy(lat, lng, z)[0] - x0) * 256
    assert med[land][0] == pytest.approx(10 + 0.5 * px, abs=6)


def test_cell_terrain_marks_flat_lakes_as_water():
    z = 13
    x0, y0, x1, y1 = grid_terrain.tile_range((-122.34, 47.60, -122.32, 47.62), z)
    elev = np.full(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256), 6.0)  # perfectly flat, above sea level
    assert (grid_terrain.cell_terrain(elev, x0, y0, z)["water_share"] == 1).all()


# ---- grid build (synthetic terrain, fixture geodata) ------------------------------------------

from scripts import build_hazard_zones, build_outlook_grid  # noqa: E402
from scripts.common import update_sources, write_footprints, write_parking, write_places, write_zones  # noqa: E402

TSUNAMI_AT = offset(-500, 0)        # centre of the fixture tsunami zones
SLIDE_AT = offset(1000, 0)          # centre of the fixture landslide zone
FAR = offset(0, 8000)               # nothing mapped nearby
SOUTH = 47.52                        # cells south of this are "outside the city" in the synthetic terrain


def synthetic_terrain() -> dict:
    from app.geo import haversine
    ids = np.array([r * 100 + c for r in range(GRID.rows) for c in range(GRID.cols)], dtype=np.int32)
    centers = [GRID.center(int(c)) for c in ids]
    d = np.array([haversine(c, TSUNAMI_AT) for c in centers])
    slide = np.array([haversine(c, SLIDE_AT) for c in centers])
    return {
        "cell_id": ids,
        "elev_median": 2.0 + d / 20.0,                                 # 2 m in the tsunami zone, rising inland
        "slope_p90": np.where(slide < 200, 25.0, 3.0),
        "water_share": np.array([1.0 if lng < -122.44 else 0.0 for _, lng in centers]),
        "in_city": [lat >= SOUTH for lat, _ in centers],
    }


def write_fixture_geodata(directory: Path) -> None:
    write_places(PLACES, directory)
    write_parking(PARKING, directory)
    write_zones(ZONES, directory)
    write_footprints(build_hazard_zones.footprints(ZONES), directory)
    update_sources(SOURCES, directory)


@pytest.fixture(scope="module")
def built_dir(tmp_path_factory):
    """Fixture geodata + synthetic terrain + the exposure grid, built once for the module."""
    directory = tmp_path_factory.mktemp("outlook-data")
    write_fixture_geodata(directory)
    terrain = synthetic_terrain()
    build_outlook_grid.write_table(build_outlook_grid.terrain_table(
        {k: terrain[k] for k in ("cell_id", "slope_p90", "water_share")}
        | {"elev_median": terrain["elev_median"], "elev_min": terrain["elev_median"] - 1},
        terrain["in_city"]), directory / grid_terrain.TERRAIN_FILE)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("CRIMERADAR_BACKEND_DATA", str(directory))
        geodata.reload()
        zones = geodata.zones_in_bbox(build_outlook_grid.GRID_BBOX)
        places = {h: geodata.all_places(geodata.HAZARD_PLACE_KINDS[h]) for h in hx.SCORED_HAZARDS}
        rows = build_outlook_grid.exposure_rows(build_outlook_grid.read_terrain(directory / grid_terrain.TERRAIN_FILE),
                                                zones, places, samples=6)
        build_outlook_grid.write_exposure(rows, directory)
    geodata.reload()
    return directory


@pytest.fixture
def data(built_dir, monkeypatch):
    monkeypatch.setenv("CRIMERADAR_BACKEND_DATA", str(built_dir))
    geodata.reload()
    hx.reload()
    yield built_dir
    geodata.reload()
    hx.reload()


def score(hazard: str, at: tuple[float, float]) -> tuple[int, str] | None:
    hc = hx.cells(hazard)
    i = hc.index(hx.cell_for(*at))
    return None if i is None else (int(hc.score[i]), hc.level[i])


def test_exposure_scores_follow_zones_and_terrain(data):
    assert hx.hazards() == list(hx.SCORED_HAZARDS)
    assert score("tsunami", TSUNAMI_AT)[1] == "high"
    assert score("earthquake", CENTER)[0] >= 40                       # liquefaction zone
    assert score("flood", SLIDE_AT)[0] > score("flood", FAR)[0]      # landslide zone and a steep slope
    assert score("earthquake", SLIDE_AT)[0] > 0
    assert score("volcano", offset(0, -3000))[1] == "high"           # lahar zone
    for hazard in hx.SCORED_HAZARDS:
        assert score(hazard, FAR) == (0, "low")
    assert hx.cells("tsunami").index(hx.cell_for(47.6, -122.45)) is None   # water cells are not scored
    tsunami = hx.cells("tsunami")
    factors = tsunami.factors_at(tsunami.index(hx.cell_for(*TSUNAMI_AT)))
    assert factors["zoneShare"]["high"] > 0.5 and factors["elevationM"] < 12 and factors["inCity"] is True
    assert factors["zoneDistanceM"] == 0 and factors["placeDistanceM"] is not None


def test_exposure_measures_the_distance_to_the_nearest_zone(data):
    hc = hx.cells("tsunami")
    f = hc.factors_at(hc.index(hx.cell_for(*offset(-1200, 0))))        # just west of the low tsunami square
    assert 0 < f["zoneDistanceM"] <= 500 and f["zone"] == 0
    assert f["lowland"] == pytest.approx(hx.lowland_factor(f["elevationM"]) * hx.zone_gate(f["zoneDistanceM"]), abs=0.01)
    assert hc.factors_at(hc.index(hx.cell_for(*FAR)))["zoneDistanceM"] is None


def test_safe_cells_are_low_inside_the_city_and_high_enough(data):
    hc = hx.cells("tsunami")
    for i in np.nonzero(hc.safe)[0][:500]:
        f = hc.factors_at(i)
        assert hc.score[i] <= hx.SAFE_MAX_SCORE and f["zone"] == 0 and f["elevationM"] >= 15
        assert hc.lat[i] >= SOUTH
    assert not hx.is_safe_cell("earthquake", 0, 0.0, 50, False)
    assert hx.is_safe_cell("earthquake", 0, 0.0, None, None)
    assert not hx.is_safe_cell("tsunami", 0, 0.0, None, True)


def test_build_main_rescores_from_saved_terrain(built_dir, tmp_path, monkeypatch, capsys):
    for name in (geodata.PLACES_FILE, geodata.ZONES_FILE, geodata.FOOTPRINTS_FILE, geodata.SOURCES_FILE,
                 grid_terrain.TERRAIN_FILE):
        (tmp_path / name).write_bytes((built_dir / name).read_bytes())
    monkeypatch.setenv("CRIMERADAR_BACKEND_DATA", str(tmp_path))
    try:
        assert build_outlook_grid.main(["--skip-terrain", "--samples", "4"]) == 0
        assert (tmp_path / hx.EXPOSURE_FILE).exists()
        assert "tsunami:" in capsys.readouterr().out
    finally:
        geodata.reload()
        hx.reload()


def test_build_main_without_terrain_stops(tmp_path, monkeypatch):
    monkeypatch.setenv("CRIMERADAR_BACKEND_DATA", str(tmp_path))
    assert build_outlook_grid.main(["--skip-terrain"]) == 1


class FakeTiles:
    """Serves synthetic terrarium tiles: a plane rising to the east (so nothing looks like a lake)."""

    def __init__(self, fail: bool = False):
        self.calls, self.fail = 0, fail

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url):
        from PIL import Image
        self.calls += 1
        if self.fail:
            raise httpx.ConnectError("offline")
        z, x, y = (int(v) for v in url.rsplit(".", 1)[0].split("/")[-3:])
        elev = np.tile(20.0 + 0.3 * ((x % 8) * 256 + np.arange(256)), (256, 1))
        buf = io.BytesIO()
        Image.fromarray(terrarium_rgb(elev), "RGB").save(buf, format="PNG")
        return httpx.Response(200, content=buf.getvalue(), request=httpx.Request("GET", url))


def test_build_terrain_with_fake_tiles_caches_and_keeps_previous_on_failure(tmp_path, monkeypatch):
    fake = FakeTiles()
    monkeypatch.setattr(build_outlook_grid, "http_client", lambda timeout: fake)
    monkeypatch.setattr(build_outlook_grid, "city_limits", lambda client: box(-122.36, 47.58, -122.30, 47.64))
    terrain, entries, failed = build_outlook_grid.build_terrain(tmp_path, 13)
    assert not failed and len(terrain["cell_id"]) == GRID.rows * GRID.cols
    assert {e["key"]: e["status"] for e in entries} == {"aws-terrain-tiles": "ok", "seattle-city-limits": "ok"}
    assert 0 < sum(1 for v in terrain["in_city"] if v) < len(terrain["in_city"])
    assert (terrain["water_share"] == 0).all() and np.nanmin(terrain["elev_median"]) >= 20
    monkeypatch.setenv("CRIMERADAR_BACKEND_DATA", str(tmp_path))
    loaded = grid_terrain.load()
    assert len(loaded) == GRID.rows * GRID.cols and len(grid_terrain.elevations()) == len(loaded)
    assert grid_terrain.water_cells() == set()
    first = fake.calls
    build_outlook_grid.build_terrain(tmp_path, 13)                 # tiles come from the cache
    assert fake.calls == first
    broken = FakeTiles(fail=True)
    monkeypatch.setattr(build_outlook_grid, "http_client", lambda timeout: broken)
    (tmp_path / "terrain_cache").rename(tmp_path / "old_cache")
    terrain2, entries2, failed2 = build_outlook_grid.build_terrain(tmp_path, 13)
    assert failed2 and entries2[0]["status"] == "error" and len(terrain2["cell_id"]) == len(terrain["cell_id"])


# ---- store ------------------------------------------------------------------------------------

def make_item(source, ident, hazard, level, hours=12, geometry=None, zones=None, group=None, confidence="medium",
              start=None):
    now = datetime.now(timezone.utc)
    start = start or now - timedelta(hours=1)
    return src.item(source, ident, hazard, level, f"{hazard} {level}", f"{hazard} summary", start,
                    now + timedelta(hours=hours), [{"name": "test", "url": "https://example.org", "observed": None}],
                    confidence, geometry or src.bbox_polygon(BBOX), zones=zones, group=group)


@pytest.fixture
def store(data):
    s = OutlookStore()
    s.replace("tsunami-gov", s.prepare([make_item("tsunami-gov", "w1", "tsunami", "imminent", confidence="high",
                                                  zones=["tsunami_inundation"])]))
    s.replace("open-meteo", s.prepare([make_item("open-meteo", "heat", "heat", "watch", confidence="low")]))
    s.replace("noaa-spc", s.prepare([
        make_item("noaa-spc", "day1-MRGL", "storm", "watch", group="spc-day1"),
        make_item("noaa-spc", "day1-ENH", "storm", "likely", group="spc-day1"),
        make_item("noaa-spc", "far", "storm", "likely", geometry=src.circle_polygon(-120.0, 47.0, 10)),
    ]))
    s.replace("gdacs", [{**s.prepare([make_item("gdacs", "old", "flood", "watch")])[0],
                         "valid_to": datetime.now(timezone.utc) - timedelta(minutes=30)}])
    s.record_status("tsunami-gov", True, "latest bulletins: Warning", 1)
    s.record_status("gdacs", False, "HTTPStatusError: 503")
    return s


def test_prepare_clips_to_zones_drops_far_items_and_keeps_most_serious(store):
    tsunami = store.items["tsunami-gov"][0]
    footprint = geodata.zone_footprint("tsunami_inundation")
    assert tsunami["area"].symmetric_difference(footprint).area < 1e-9
    assert "geometry" not in tsunami
    assert [it["id"] for it in store.items["noaa-spc"]] == ["noaa-spc:day1-ENH"]


def test_item_area_without_zones_or_footprints(empty_data_dir):
    poly = src.bbox_polygon(BBOX)
    assert outlook_store.item_area(poly, ["tsunami_inundation"]).equals(outlook_store.item_area(poly))
    assert outlook_store.item_area(None) is None


def test_near_point_order_and_distance(store):
    near = store.near_point(*TSUNAMI_AT)
    assert [it["id"] for it, _ in near] == ["tsunami-gov:w1", "noaa-spc:day1-ENH", "open-meteo:heat"]
    assert all(d == 0 for _, d in near)
    east = store.near_point(47.61, -121.98)                        # 18 km east of the box, 26 km from the zones
    assert {it["id"] for it, _ in east} == {"noaa-spc:day1-ENH", "open-meteo:heat"}
    from app.geo import haversine
    assert east[0][1] == pytest.approx(haversine((47.61, -121.98), (47.61, -122.22)), rel=0.01)
    assert store.near_point(47.20, -122.33) == []                  # ~31 km away
    assert store.counts() == {"tsunami-gov": 1, "open-meteo": 1, "noaa-spc": 1, "gdacs": 0}


def test_in_bbox_and_prune(store):
    ids = [it["id"] for it in store.in_bbox(BBOX)]
    assert ids[-1] == "tsunami-gov:w1" and ids[0] == "open-meteo:heat"   # least serious first
    assert store.in_bbox((-100, 30, -99, 31)) == []
    assert store.prune() == 0                                           # the gdacs item ended 30 min ago
    assert store.prune(datetime.now(timezone.utc) + timedelta(hours=2)) == 1


def test_snapshot_round_trip(store, tmp_path):
    path = tmp_path / outlook_store.SNAPSHOT_NAME
    store.save_snapshot(path)
    fresh = OutlookStore()
    assert fresh.load_snapshot(path)
    assert fresh.counts() == store.counts()
    a, b = store.items["tsunami-gov"][0], fresh.items["tsunami-gov"][0]
    assert a["valid_to"] == b["valid_to"] and a["area"].symmetric_difference(b["area"]).area < 1e-8
    assert fresh.source_status()["gdacs"]["status"] == "error"
    assert fresh.updated_at() == store.updated_at()
    path.write_text('{"version": 99}')
    assert OutlookStore().load_snapshot(path) is False
    assert OutlookStore().load_snapshot(tmp_path / "missing.json") is False


# ---- refresher with mocked HTTP ----------------------------------------------------------------

SEATTLE_ZONE = {"type": "Feature", "geometry": src.bbox_polygon((-122.40, 47.55, -122.30, 47.65))}


def feed_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    assert "User-Agent" in request.headers
    if url.startswith(outlook_feeds.SOURCES["nasa-eonet"]["url"]):
        return httpx.Response(200, json=fixture("eonet.json"))
    if url.startswith(outlook_feeds.SOURCES["gdacs"]["url"]):
        return httpx.Response(200, json=fixture("gdacs.json"))
    if url.startswith(outlook_feeds.SOURCES["tsunami-gov"]["url"]):
        return httpx.Response(200, content=(FIX / "tsunami_paaq.xml").read_bytes())
    if url.startswith("https://api.weather.gov/points/"):
        return httpx.Response(200, json={"properties": {
            "forecastZone": "https://api.weather.gov/zones/forecast/WAZ558",
            "county": "https://api.weather.gov/zones/county/WAC033"}})
    if url.startswith(outlook_feeds.SOURCES["nws"]["url"]):
        assert request.url.params["zone"] == "WAC033,WAZ558"
        return httpx.Response(200, json=fixture("nws_alerts.json"))
    if url.endswith("/zones/forecast/NVZ034"):
        return httpx.Response(200, json=SEATTLE_ZONE)
    if "/zones/" in url:
        return httpx.Response(404, json={"title": "Not Found"})
    nwps = outlook_feeds.SOURCES["nwps"]["url"]
    if url.startswith(nwps + "/SQUW1/stageflow"):
        return httpx.Response(200, json=fixture("nwps_stageflow.json"))
    if url.startswith(nwps + "/SQUW1"):
        return httpx.Response(200, json=fixture("nwps_gauge.json"))
    if url.startswith(nwps):
        return httpx.Response(200, json={"gauges": [
            {"lid": "SQUW1", "status": {"observed": {"floodCategory": "no_flooding"}}},
            {"lid": "NOPE1", "status": {"observed": {"floodCategory": "not_defined"}}}]})
    if url.startswith("https://www.spc.noaa.gov/products/outlook/day"):
        return httpx.Response(200, json=fixture("spc_day1.json"))
    if url.startswith(outlook_feeds.SOURCES["noaa-wpc-ero"]["url"]):
        return httpx.Response(200, json=fixture("ero_day1.json"))
    if url.startswith(outlook_feeds.SOURCES["open-meteo"]["url"]):
        return httpx.Response(200, json=fixture("open_meteo.json"))
    if url.startswith(outlook_feeds.SOURCES["open-meteo-air"]["url"]):
        return httpx.Response(200, json=fixture("open_meteo_air.json"))
    if url.startswith(outlook_feeds.SOURCES["usgs-quakes"]["url"]):
        return httpx.Response(200, json=fixture("usgs_quakes.json"))
    raise AssertionError(f"unexpected request {url}")


def mock_client(handler=feed_handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), headers={"User-Agent": "test"})


@pytest.fixture
def fixed_now(monkeypatch):
    monkeypatch.setattr(outlook_store, "utcnow", lambda: NOW)
    outlook_feeds._region_zones.clear()
    outlook_feeds._zone_shapes.clear()


async def _refresh(store: OutlookStore, name: str) -> dict:
    async with mock_client() as client:
        return await store.refresh_source(client, name)


def test_refresh_nws_uses_zone_shapes_and_saves_snapshot(data, fixed_now, tmp_path):
    s = OutlookStore(snapshot=tmp_path / outlook_store.SNAPSHOT_NAME)
    summary = asyncio.run(_refresh(s, "nws"))
    assert summary["parsed"] == 4 and "WAC033" in summary["note"]
    by_title = {it["title"]: it for it in s.items["nws"]}
    assert "Flood Warning" not in by_title                         # its own polygon is in Florida
    assert by_title["Winter Storm Warning"]["area"].covers(Point(-122.35, 47.6))
    assert not by_title["Winter Storm Warning"]["area"].covers(Point(-122.45, 47.7))  # zone shape, not the box
    assert s.source_status()["nws"]["status"] == "ok"
    saved = json.loads((tmp_path / outlook_store.SNAPSHOT_NAME).read_text())
    assert saved["status"]["nws"]["item_count"] == len(s.items["nws"])


@pytest.mark.parametrize("name,kept", [("nasa-eonet", 3), ("gdacs", 1), ("tsunami-gov", 0), ("nwps", 0),
                                       ("noaa-spc", 0), ("noaa-wpc-ero", 0), ("open-meteo", 0),
                                       ("open-meteo-air", 0), ("usgs-quakes", 0)])
def test_refresh_each_source(data, fixed_now, name, kept):
    s = OutlookStore()
    summary = asyncio.run(_refresh(s, name))
    assert summary["kept"] == kept and s.source_status()[name]["item_count"] == kept


def test_refresh_failure_keeps_previous_items_and_backs_off(store):
    async def run():
        async with mock_client(lambda r: httpx.Response(503)) as client:
            return await store.refresh_safely(client, "tsunami-gov")

    assert asyncio.run(run()) is False
    st = store.source_status()["tsunami-gov"]
    assert st["status"] == "error" and "503" in st["message"] and st["last_success"] is not None
    assert len(store.items["tsunami-gov"]) == 1
    feed = outlook_store.Feed("nws", 600)
    for _ in range(12):
        feed.done(False)
    assert feed.next_run - outlook_store.time.monotonic() <= outlook_store.MAX_BACKOFF


def test_run_refresher_fetches_every_source_until_cancelled(data, fixed_now):
    s = OutlookStore()

    async def run():
        task = asyncio.create_task(outlook_store.run_refresher(s, client=mock_client(), tick=0.01))
        for _ in range(1000):
            await asyncio.sleep(0.01)
            if len(s.source_status()) == len(outlook_feeds.FETCHERS):
                break
        await outlook_store.stop(task)
        return task

    task = asyncio.run(run())
    assert task.cancelled()
    assert {k: v["status"] for k, v in s.source_status().items()} == {k: "ok" for k in outlook_feeds.FETCHERS}


def test_lifespan_offline_loads_snapshot_without_refresher(store, data, tmp_path, monkeypatch):
    store.save_snapshot(tmp_path / outlook_store.SNAPSHOT_NAME)
    monkeypatch.setenv("CRIMERADAR_BACKEND_DATA", str(tmp_path))
    fresh = OutlookStore()
    monkeypatch.setattr(outlook_store, "STORE", fresh)

    def no_task(*a, **k):
        raise AssertionError("the refresher must not start in offline mode")

    monkeypatch.setattr(outlook_store, "run_refresher", no_task)
    with TestClient(app) as c:
        body = c.get("/api/outlook/sources").json()
    assert fresh.snapshot == tmp_path / outlook_store.SNAPSHOT_NAME and fresh.counts() == store.counts()
    tsunami = next(s for s in body["sources"] if s["key"] == "tsunami-gov")
    assert tsunami["status"] == "ok" and tsunami["itemCount"] == 1


# ---- API ---------------------------------------------------------------------------------------

@pytest.fixture
def client(store, monkeypatch):
    monkeypatch.setattr(outlook_store, "STORE", store)
    with TestClient(app) as c:
        yield c


def test_outlook_point(client):
    r = client.post("/api/outlook", json={"lat": TSUNAMI_AT[0], "lng": TSUNAMI_AT[1]})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert set(body) == {"location", "outlook", "updatedAt", "attribution", "disclaimer"}
    assert body["location"]["inRegion"] and "cannot be predicted" in body["disclaimer"]
    assert [i["id"] for i in body["outlook"]] == ["tsunami-gov:w1", "noaa-spc:day1-ENH", "open-meteo:heat"]
    for i in body["outlook"]:
        assert set(i) == {"id", "hazard", "hazardLabel", "level", "title", "summary", "validFrom", "validTo",
                          "confidence", "sources", "distanceKm"}
        assert i["validTo"].endswith("Z") and all(set(s) == {"name", "url", "observed"} for s in i["sources"])
    exposure = body["location"]["exposure"]
    assert [e["hazard"] for e in exposure] == list(hx.SCORED_HAZARDS)
    assert exposure[0] == {"hazard": "tsunami", "hazardLabel": "Tsunami", **dict(zip(("score", "level"),
                                                                                   score("tsunami", TSUNAMI_AT)))}
    assert "Open-Meteo" in body["attribution"] and "NOAA" in body["attribution"]
    assert body["updatedAt"].endswith("Z")


def test_outlook_point_outside_the_grid_and_validation(client):
    body = client.post("/api/outlook", json={"lat": 40.0, "lng": -100.0}).json()
    assert body["location"] == {"lat": 40.0, "lng": -100.0, "cellId": None, "inRegion": False, "exposure": []}
    assert body["outlook"] == [] and body["attribution"] == ""
    assert client.post("/api/outlook", json={"lat": 95, "lng": 0}).status_code == 422
    assert client.post("/api/outlook", json={"lat": 47.6}).status_code == 422
    assert client.get("/api/outlook", params={"lat": 47.6, "lng": -122.3}).status_code == 405


def test_outlook_areas(client):
    r = client.get("/api/outlook/areas", params={"bbox": ",".join(map(str, BBOX))})
    assert r.status_code == 200
    body = r.json()
    assert body["type"] == "FeatureCollection" and "disclaimer" in body
    assert [f["id"] for f in body["features"]][-1] == "tsunami-gov:w1"
    for f in body["features"]:
        assert f["geometry"]["type"] == "MultiPolygon"
        assert f["properties"]["level"] in ("watch", "likely", "imminent") and f["properties"]["hazardLabel"]
    assert client.get("/api/outlook/areas").json()["features"]
    assert client.get("/api/outlook/areas", params={"bbox": "1,2"}).status_code == 422


def test_outlook_sources(client):
    body = client.get("/api/outlook/sources").json()
    by_key = {s["key"]: s for s in body["sources"]}
    assert set(outlook_feeds.SOURCES) <= set(by_key)
    assert {"fema-nfhl", "seattle-tsunami-cascadia"} <= set(by_key)
    assert by_key["gdacs"]["status"] == "error" and "503" in by_key["gdacs"]["message"]
    assert by_key["nws"]["status"] == "never" and by_key["nws"]["lastFetch"] is None
    assert by_key["tsunami-gov"]["active"] == 1 and by_key["tsunami-gov"]["lastSuccess"].endswith("Z")
    assert "non-commercial" in by_key["open-meteo"]["license"]
    assert "Open-Meteo.com" in by_key["open-meteo"]["attribution"]
    for s in body["sources"]:
        assert s["license"] and s["status"] in ("ok", "error", "skipped", "never")
    assert body["exposureGrid"] is True


def test_hazard_grid(client):
    r = client.get("/api/hazard-grid", params={"hazard": "tsunami"})
    assert r.status_code == 200 and r.headers["cache-control"].startswith("public")
    body = r.json()
    assert body["hazard"] == "tsunami" and body["levels"] == {"high": 50, "moderate": 20}
    feats = body["features"]
    assert len(feats) == len(hx.cells("tsunami")) and sum(body["counts"].values()) == len(feats)
    scores = [f["properties"]["score"] for f in feats]
    assert scores == sorted(scores, reverse=True) and feats[0]["properties"]["level"] == "high"
    p = feats[0]["properties"]
    assert set(p) == {"cellId", "score", "level", "factors"} and 0 <= p["score"] <= 100
    assert feats[0]["geometry"]["coordinates"][0] == GRID.ring(p["cellId"])
    assert body["attribution"] and body["sources"]
    slim = client.get("/api/hazard-grid", params={"hazard": "tsunami", "level": "high,moderate",
                                                   "factors": "false", "bbox": "-122.40,47.55,-122.30,47.65"}).json()
    assert slim["features"] and {f["properties"]["level"] for f in slim["features"]} <= {"high", "moderate"}
    assert "factors" not in slim["features"][0]["properties"] and len(slim["features"]) < len(feats)
    assert client.get("/api/hazard-grid", params={"hazard": "heat"}).status_code == 422
    assert client.get("/api/hazard-grid", params={"hazard": "tsunami", "level": "bad"}).status_code == 422
    assert client.get("/api/hazard-grid").status_code == 422


def test_hazard_grid_not_built(empty_data_dir):
    hx.reload()
    with TestClient(app) as c:
        assert c.get("/api/hazard-grid", params={"hazard": "flood"}).status_code == 503
        assert c.post("/api/safe-areas", json={"lat": 47.6, "lng": -122.3, "hazard": "flood"}).status_code == 503


def test_safe_areas_tsunami(client):
    r = client.post("/api/safe-areas", json={"lat": TSUNAMI_AT[0], "lng": TSUNAMI_AT[1], "hazard": "tsunami",
                                             "limit": 3})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["hazard"] == "tsunami" and body["advice"] and body["location"]["level"] == "high"
    assert len(body["areas"]) == 3
    for a in body["areas"]:
        assert set(a) == {"cellId", "lat", "lng", "distanceM", "score", "level", "reason"}
        assert a["level"] == "low" and a["score"] <= 10 and "High ground" in a["reason"]
    dists = [a["distanceM"] for a in body["areas"]]
    assert dists == sorted(dists)
    from app.geo import haversine
    pts = [(a["lat"], a["lng"]) for a in body["areas"]]
    assert all(haversine(p, q) >= 400 for i, p in enumerate(pts) for q in pts[i + 1:])
    names = [p["name"] for p in body["places"]]
    # The hub at the centre sits in a cell the low tsunami zone reaches, so it is not offered.
    assert names[0] == "Park assembly point" and "Center Emergency Hub" not in names
    for p in body["places"]:
        assert {"id", "name", "kind", "kindLabel", "lat", "lng", "distanceM", "address", "phone", "openingHours",
                "source", "score", "level", "reason"} <= set(p)
        assert p["level"] == "low" and "low-exposure area" in p["reason"]
    assert body["attribution"] and "disclaimer" in body


def test_safe_areas_unscored_hazard_ranks_like_nearest(client):
    body = client.post("/api/safe-areas", json={"lat": CENTER[0], "lng": CENTER[1], "hazard": "heat",
                                                "limit": 3}).json()
    assert body["areas"] == [] and body["location"]["score"] is None and body["advice"] is None
    expected = [p.name for p in geodata.nearest_for_hazard(CENTER[0], CENTER[1], "heat", limit=3)]
    assert [p["name"] for p in body["places"]] == expected
    assert body["places"][0]["kind"] == "hospital" and "No exposure map" in body["note"]


def test_safe_areas_validation(client):
    def post(**kw):
        return client.post("/api/safe-areas", json={"lat": CENTER[0], "lng": CENTER[1], **kw})

    assert post(hazard="nope").status_code == 422
    assert post().status_code == 422
    assert post(hazard="flood", limit=11).status_code == 422
    assert client.get("/api/safe-areas").status_code == 405
