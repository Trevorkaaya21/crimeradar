"""Hazard zones API and the hazard-zone build rules (offline fixtures)."""

from __future__ import annotations

import json

import pytest
import shapely
from fastapi.testclient import TestClient
from shapely.geometry import box, mapping

from app.main import app

from .conftest import ZONES, offset


@pytest.fixture
def client():
    return TestClient(app)


# ---- /api/hazard-zones ----------------------------------------------------------------------

def test_hazard_zones_all(client, geodata_dir):
    response = client.get("/api/hazard-zones")
    assert response.status_code == 200 and "max-age" in response.headers["cache-control"]
    body = response.json()
    assert body["type"] == "FeatureCollection" and len(body["features"]) == len(ZONES)
    levels = [f["properties"]["level"] for f in body["features"]]
    assert levels == sorted(levels, key=["low", "moderate", "high"].index)
    for f in body["features"]:
        assert f["geometry"]["type"] == "MultiPolygon"
        assert set(f["properties"]) == {"id", "hazard", "kind", "level", "name", "source"}
    assert {s["key"] for s in body["sources"]} == {z["source"] for z in ZONES}
    assert all(s["license"] for s in body["sources"]) and "fema-nfhl attribution" in body["attribution"]


def test_hazard_zones_by_hazard_bbox_and_kind(client, geodata_dir):
    quake = client.get("/api/hazard-zones", params={"hazard": "earthquake"}).json()
    assert {f["properties"]["kind"] for f in quake["features"]} == {"liquefaction", "landslide"}
    assert {f["properties"]["hazard"] for f in quake["features"]} == {"earthquake"}  # listed for the asked hazard
    (s, w), (n, e) = offset(-1200, -500), offset(-100, 500)
    west = client.get("/api/hazard-zones", params={"bbox": f"{w},{s},{e},{n}", "hazard": "tsunami"}).json()
    assert [f["properties"]["level"] for f in west["features"]] == ["low", "high"]
    assert {s["key"] for s in west["sources"]} == {"seattle-tsunami-cascadia"}
    lahar = client.get("/api/hazard-zones", params={"kind": "LAHAR"}).json()
    assert [f["properties"]["kind"] for f in lahar["features"]] == ["lahar"]
    assert client.get("/api/hazard-zones", params={"hazard": "heat"}).json()["features"] == []


@pytest.mark.parametrize("params", [{"hazard": "nope"}, {"kind": "volcano"}, {"bbox": "1,2,3"}, {"bbox": "3,2,1,4"}])
def test_hazard_zones_bad_parameters(client, geodata_dir, params):
    assert client.get("/api/hazard-zones", params=params).status_code == 422


def test_hazard_zones_without_data(client, empty_data_dir):
    assert client.get("/api/hazard-zones").status_code == 503


# ---- build rules ----------------------------------------------------------------------------

def test_fema_rule():
    from scripts.build_hazard_zones import fema_rule

    assert fema_rule({"FLD_ZONE": "AE", "STATIC_BFE": -9999})[0:2] == (
        "high", "FEMA flood zone AE (1% annual chance, the '100-year' flood)")
    assert fema_rule({"FLD_ZONE": "AE", "STATIC_BFE": -9999})[2]["staticBfe"] is None
    assert fema_rule({"FLD_ZONE": "VE", "STATIC_BFE": 12})[0] == "high"
    assert fema_rule({"FLD_ZONE": "VE", "STATIC_BFE": 12})[2]["staticBfe"] == 12
    assert fema_rule({"FLD_ZONE": "X", "ZONE_SUBTY": "0.2 PCT ANNUAL CHANCE FLOOD HAZARD"})[0] == "moderate"
    assert fema_rule({"FLD_ZONE": "X", "ZONE_SUBTY": "AREA WITH REDUCED FLOOD RISK DUE TO LEVEE"})[0] == "low"
    assert fema_rule({"FLD_ZONE": "X", "ZONE_SUBTY": "AREA OF MINIMAL FLOOD HAZARD"}) is None
    assert fema_rule({"FLD_ZONE": "D"}) is None


def test_volcano_and_tsunami_rules():
    from scripts.build_hazard_zones import ZONE_SOURCES, volcano_rule

    assert volcano_rule({"HAZARD_TYPE": "Lahars", "VOLCANO": "Mount Rainier"})[:2] == (
        "high", "Mount Rainier lahar hazard zone")
    assert volcano_rule({"HAZARD_TYPE": "Sediment", "VOLCANO": "Mount Rainier"})[0] == "moderate"
    assert volcano_rule({"HAZARD_TYPE": "Tephra"}) is None
    rules = {s["key"]: s["rule"] for s in ZONE_SOURCES}
    level, name, extra = rules["seattle-tsunami-cascadia"]({"SimplifedInundation": 3})
    assert level == "high" and "deeper than 6 ft" in name and extra["depthClass"] == 3
    assert rules["seattle-tsunami-seattle-fault"]({"FieldDissolve": 1})[0] == "low"
    assert rules["seattle-eca-known-slides"]({"YEAR_": 1997})[1] == "Known landslide (1997)"
    assert rules["seattle-eca-known-slides"]({})[1] == "Known landslide"


def test_zone_rows_clip_and_simplify():
    from scripts.build_hazard_zones import ZONE_SOURCES, zone_rows

    src = next(s for s in ZONE_SOURCES if s["key"] == "fema-nfhl")
    clip = box(-122.40, 47.50, -122.30, 47.60)
    features = [
        {"geometry": mapping(box(-122.35, 47.55, -122.25, 47.65)),  # half inside the clip box
         "properties": {"OBJECTID": 1, "FLD_AR_ID": "53033C_1", "FLD_ZONE": "AE", "STATIC_BFE": -9999}},
        {"geometry": mapping(box(-122.0, 47.0, -121.9, 47.1)),  # outside
         "properties": {"OBJECTID": 2, "FLD_ZONE": "AE"}},
        {"geometry": mapping(box(-122.35, 47.55, -122.34, 47.56)),  # minimal hazard: skipped
         "properties": {"OBJECTID": 3, "FLD_ZONE": "X", "ZONE_SUBTY": "AREA OF MINIMAL FLOOD HAZARD"}},
        {"geometry": None, "properties": {"OBJECTID": 4, "FLD_ZONE": "AE"}},
    ]
    rows = zone_rows(src, features, clip)
    assert len(rows) == 1
    row = rows[0]
    assert (row["source"], row["source_ref"], row["kind"], row["level"]) == ("fema-nfhl", "53033C_1", "flood_zone", "high")
    assert row["geometry"].geom_type == "MultiPolygon"
    assert row["geometry"].bounds == pytest.approx((-122.35, 47.55, -122.30, 47.60))
    assert row["properties"] == {"fldZone": "AE"}


def test_dissolve_merges_per_tile_and_level():
    from scripts.build_hazard_zones import dissolve

    def r(i, x, level="moderate"):
        return {"hazard": "flood", "kind": "landslide", "source": "seattle-eca-steep-slopes", "source_ref": str(i),
                "name": "Steep slope, 40% grade or more", "level": level, "license": "x", "properties": {},
                "geometry": shapely.MultiPolygon([box(x, 47.601, x + 0.001, 47.602)])}
    rows = [r(1, -122.335), r(2, -122.334), r(3, -122.333, "high"), r(4, -122.305)]
    out = dissolve(rows)
    assert sorted((o["properties"]["mergedFeatures"], o["level"]) for o in out) == [
        (1, "high"), (1, "moderate"), (2, "moderate")]
    merged = next(o for o in out if o["properties"]["mergedFeatures"] == 2)
    assert merged["geometry"].area == pytest.approx(0.000002, rel=1e-6)
    assert merged["source_ref"].startswith("tile-")


def test_fetch_arcgis_pages():
    from scripts import build_hazard_zones

    pages = [{"features": [{"id": 1}, {"id": 2}], "exceededTransferLimit": True},
             {"features": [{"id": 3}], "properties": {"exceededTransferLimit": False}}]
    seen = []

    class Client:
        def get(self, url, params):
            seen.append(params["resultOffset"])

            class R:
                def raise_for_status(self):
                    pass

                def json(self):
                    return pages[len(seen) - 1]
            return R()

    out = build_hazard_zones.fetch_arcgis(Client(), "https://example.org/layer", (-1, -1, 1, 1), "OBJECTID", page=2)
    assert [f["id"] for f in out] == [1, 2, 3] and seen == [0, 2]


def test_update_sources_keeps_other_entries(tmp_path):
    from scripts.common import update_sources

    update_sources([{"key": "osm", "category": "places", "status": "ok", "count": 5, "fetchedAt": "t1"}], tmp_path)
    update_sources([{"key": "fema-nfhl", "category": "zones", "status": "ok", "count": 2, "fetchedAt": "t2"}], tmp_path)
    update_sources([{"key": "osm", "category": "places", "status": "error"}], tmp_path)
    sources = {s["key"]: s for s in json.loads((tmp_path / "sources.json").read_text())["sources"]}
    assert set(sources) == {"osm", "fema-nfhl"}
    assert sources["osm"] == {"key": "osm", "category": "places", "status": "error", "count": 5, "fetchedAt": "t1"}
