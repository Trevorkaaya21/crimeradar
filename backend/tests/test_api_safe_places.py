"""Safe places API and the safe places / parking build rules (offline fixtures)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import geodata
from app.main import app

from .conftest import CENTER, offset

PROPERTY_KEYS = {"id", "name", "kind", "kindLabel", "address", "phone", "openingHours", "source"}
PLACE_KEYS = PROPERTY_KEYS | {"lat", "lng", "distanceM"}
DOWNTOWN = {"lat": CENTER[0], "lng": CENTER[1]}


@pytest.fixture
def client():
    return TestClient(app)


def wide_bbox():
    (s, w), (n, e) = offset(-6000, -6000), offset(6000, 6000)
    return f"{w},{s},{e},{n}"


# ---- /api/hazards ---------------------------------------------------------------------------

def test_hazards_cover_every_key(client, empty_data_dir):
    response = client.get("/api/hazards")
    assert response.status_code == 200 and "max-age" in response.headers["cache-control"]
    hazards = response.json()["hazards"]
    assert [h["key"] for h in hazards] == list(geodata.HAZARD_KEYS)
    guidance = {h["key"]: h["placeKinds"] for h in hazards}
    assert all(h["label"] == geodata.HAZARDS[h["key"]] and h["placeKinds"] for h in hazards)
    assert all(set(kinds) <= set(geodata.KINDS) and "social_shelter" not in kinds for kinds in guidance.values())
    assert guidance["conflict"][:4] == ["bomb_shelter", "bunker", "underground_station", "shelter"]
    assert guidance["earthquake"][:2] == ["assembly_point", "emergency_hub"]
    assert guidance["crime"][0] == "police" and guidance["hazmat"][0] == "shelter"


# ---- /api/safe-places -----------------------------------------------------------------------

def test_safe_places_in_box(client, geodata_dir):
    response = client.get("/api/safe-places", params={"bbox": wide_bbox()})
    assert response.status_code == 200
    body = response.json()
    assert body["type"] == "FeatureCollection" and body["truncated"] is False
    assert body["attribution"].startswith(geodata.OSM_ATTRIBUTION)
    assert {s["key"] for s in body["sources"]} == {"osm", "seattle-emergency-hubs"}
    names = set()
    for f in body["features"]:
        assert f["geometry"]["type"] == "Point" and len(f["geometry"]["coordinates"]) == 2
        assert set(f["properties"]) == PROPERTY_KEYS and f["id"] == f["properties"]["id"]
        assert f["properties"]["kindLabel"] == geodata.KIND_LABELS[f["properties"]["kind"]]
        names.add(f["properties"]["name"])
    assert "Plaza assembly point" not in names and "Night shelter" not in names
    assert "Center Emergency Hub" in names


def test_safe_places_kind_filter(client, geodata_dir):
    body = client.get("/api/safe-places", params={"bbox": wide_bbox(), "kinds": "police,social_shelter"}).json()
    assert {f["properties"]["kind"] for f in body["features"]} == {"police", "social_shelter"}


def test_safe_places_empty_box(client, geodata_dir):
    body = client.get("/api/safe-places", params={"bbox": "-150.1,10.0,-150.0,10.1"}).json()
    assert body["features"] == [] and body["truncated"] is False


def test_safe_places_without_data(client, empty_data_dir):
    assert client.get("/api/safe-places", params={"bbox": wide_bbox()}).status_code == 503
    assert client.post("/api/safe-places/nearest", json=DOWNTOWN).status_code == 503


# ---- POST /api/safe-places/nearest ----------------------------------------------------------

def test_nearest(client, geodata_dir):
    response = client.post("/api/safe-places/nearest", json={**DOWNTOWN, "hazard": "crime", "limit": 3})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["hazard"] == "crime" and body["attribution"].startswith(geodata.OSM_ATTRIBUTION)
    places = body["places"]
    assert [p["kind"] for p in places] == ["police", "police", "fire_station"]
    assert all(set(p) == PLACE_KEYS for p in places)
    assert places[0]["name"] == "Seattle Police West Precinct" and places[0]["distanceM"] == 600


def test_nearest_defaults_and_kinds(client, geodata_dir):
    body = client.post("/api/safe-places/nearest", json=DOWNTOWN).json()
    assert body["hazard"] is None and len(body["places"]) == 5
    d = [p["distanceM"] for p in body["places"]]
    assert d == sorted(d)
    asked = client.post("/api/safe-places/nearest", json={**DOWNTOWN, "kinds": ["social_shelter"]}).json()
    assert [p["name"] for p in asked["places"]] == ["Night shelter"]
    hazard_case = client.post("/api/safe-places/nearest", json={**DOWNTOWN, "hazard": " Crime "}).json()
    assert hazard_case["hazard"] == "crime"


@pytest.mark.parametrize("body", [
    {"lng": -122.3},
    {"lat": 91, "lng": -122.3},
    {"lat": 47.6, "lng": -181},
    {"lat": "nan", "lng": -122.3},
    {"lat": 47.6, "lng": -122.3, "hazard": "zombies"},
    {"lat": 47.6, "lng": -122.3, "kinds": ["castle"]},
    {"lat": 47.6, "lng": -122.3, "limit": 0},
    {"lat": 47.6, "lng": -122.3, "limit": 21},
])
def test_nearest_bad_body(client, geodata_dir, body):
    assert client.post("/api/safe-places/nearest", json=body).status_code == 422


def test_nearest_is_post_only(client, geodata_dir):
    assert client.get("/api/safe-places/nearest", params=DOWNTOWN).status_code == 405


@pytest.mark.parametrize("url", [
    "/api/safe-places",
    "/api/safe-places?bbox=1,2,3",
    "/api/safe-places?bbox=a,b,c,d",
    "/api/safe-places?bbox=3,2,1,4",
    "/api/safe-places?bbox=-122.4,47.6,-122.3,95",
    "/api/safe-places?bbox=-122.46,47.48,-122.22,47.75&kinds=castle",
])
def test_bad_parameters(client, geodata_dir, url):
    assert client.get(url).status_code == 422


# ---- build rules: OSM tags ------------------------------------------------------------------

@pytest.mark.parametrize("tags, kind", [
    ({"amenity": "hospital", "emergency": "yes"}, "hospital"),
    ({"amenity": "hospital", "emergency": "no"}, None),
    ({"amenity": "police"}, "police"),
    ({"amenity": "fire_station"}, "fire_station"),
    ({"amenity": "community_centre"}, "community_centre"),
    ({"emergency": "assembly_point"}, "assembly_point"),
    ({"amenity": "shelter", "shelter_type": "bomb_shelter"}, "bomb_shelter"),
    ({"amenity": "shelter", "shelter_type": "bomb_shelter", "access": "private"}, None),
    ({"amenity": "shelter", "shelter_type": "public_transport"}, None),
    ({"amenity": "shelter", "shelter_type": "picnic_shelter"}, None),
    ({"amenity": "shelter", "shelter_type": "gazebo"}, None),
    ({"amenity": "shelter"}, None),
    ({"amenity": "social_facility", "social_facility": "shelter"}, "social_shelter"),
    ({"emergency": "shelter"}, "shelter"),
    ({"amenity": "refugee_site"}, "shelter"),
    ({"railway": "station", "station": "subway", "name": "Westlake"}, "underground_station"),
    ({"public_transport": "station", "location": "underground"}, "underground_station"),
    ({"railway": "station", "station": "light_rail"}, None),
    ({"railway": "station", "station": "light_rail", "level": "-1"}, "underground_station"),
    ({"railway": "station", "station": "light_rail", "level": "-2;-1"}, "underground_station"),
    ({"railway": "station", "station": "light_rail", "layer": "-1"}, None),
    ({"railway": "station", "station": "light_rail", "name": "Capitol Hill"}, "underground_station"),
    ({"railway": "station", "station": "monorail", "name": "Westlake Center", "level": "-1"}, None),
    ({"railway": "station", "station": "funicular", "location": "underground"}, None),
    ({"military": "bunker"}, None),
    ({"building": "bunker", "access": "yes"}, "bunker"),
])
def test_osm_classification(tags, kind):
    from scripts.build_safe_places import classify_osm

    assert classify_osm(tags) == kind


def test_osm_rows_use_way_centers():
    from scripts.build_safe_places import osm_rows

    rows = osm_rows([
        {"type": "way", "id": 7, "center": {"lat": 47.6, "lon": -122.3},
         "tags": {"amenity": "hospital", "name": "General", "addr:housenumber": "1", "addr:street": "Main St",
                  "addr:city": "Seattle", "capacity": "120 beds"}},
        {"type": "node", "id": 8, "lat": 47.61, "lon": -122.31, "tags": {"amenity": "shelter"}},
        {"type": "node", "id": 9, "lat": 47.62, "lon": -122.32, "tags": {"emergency": "assembly_point"}},
    ])
    assert [(r["source_ref"], r["kind"], r["lat"], r["lng"]) for r in rows] == [
        ("way/7", "hospital", 47.6, -122.3), ("node/9", "assembly_point", 47.62, -122.32)]
    assert rows[0]["address"] == "1 Main St, Seattle" and rows[0]["capacity"] == 120
    assert rows[1]["name"] == "Emergency assembly point"  # unnamed: the kind label


@pytest.mark.parametrize("tags, parking", [
    ({"amenity": "parking", "parking": "surface"}, "surface"),
    ({"amenity": "parking", "parking": "multi-storey"}, "multi-storey"),
    ({"amenity": "parking", "parking": "underground", "access": "customers"}, "underground"),
    ({"amenity": "parking"}, ""),
    ({"amenity": "parking", "parking": "surface", "access": "private"}, None),
    ({"amenity": "parking", "access": "no"}, None),
    ({"amenity": "parking", "parking": "street_side"}, None),
    ({"amenity": "parking", "parking": "garage_boxes"}, None),
    ({"amenity": "police"}, None),
])
def test_parking_classification(tags, parking):
    from scripts.build_safe_places import classify_parking

    assert classify_parking(tags) == parking


def test_parking_rows():
    from scripts.build_safe_places import parking_rows

    rows = parking_rows([
        {"type": "way", "id": 1, "center": {"lat": 47.6, "lon": -122.3},
         "tags": {"amenity": "parking", "parking": "multi-storey", "name": "Garage", "capacity": "350",
                  "fee": "yes", "access": "yes"}},
        {"type": "node", "id": 2, "lat": 47.61, "lon": -122.31, "tags": {"amenity": "parking"}},
        {"type": "way", "id": 3, "center": {"lat": 47.62, "lon": -122.32},
         "tags": {"amenity": "parking", "access": "private"}},
        {"type": "way", "id": 4, "tags": {"amenity": "parking"}},  # no center: skipped
    ])
    assert rows == [
        {"osm_ref": "way/1", "name": "Garage", "parking": "multi-storey", "capacity": 350, "fee": "yes",
         "access": "yes", "lat": 47.6, "lng": -122.3},
        {"osm_ref": "node/2", "name": None, "parking": None, "capacity": None, "fee": None, "access": None,
         "lat": 47.61, "lng": -122.31},
    ]


def test_overpass_query_has_every_feature_type():
    from scripts.build_safe_places import overpass_query

    q = overpass_query((-122.46, 47.48, -122.22, 47.75), 60)
    assert "(47.480000,-122.460000,47.750000,-122.220000)" in q  # south,west,north,east
    assert '"amenity"="parking"' in q and '"railway"="station"' in q and "out center tags" in q


class FakeResponse:
    def __init__(self, body=None, text=None):
        self._body, self._text = body, text

    def raise_for_status(self):
        pass

    def json(self):
        if self._body is None:
            raise ValueError("not JSON")
        return self._body


class FakeClient:
    def __init__(self, answers):
        self.answers, self.urls = answers, []

    def post(self, url, data, timeout):
        self.urls.append(url)
        return self.answers[url]


def test_overpass_tries_the_next_mirror():
    from scripts.build_safe_places import fetch_osm

    elements = [{"type": "node", "id": 1, "lat": 47.6, "lon": -122.3, "tags": {"amenity": "police"}}]
    client = FakeClient({"a": FakeResponse(text="white-listed usages only"),
                         "b": FakeResponse({"remark": "runtime error: timeout", "elements": []}),
                         "c": FakeResponse({"elements": elements})})
    assert fetch_osm(client, (-122.46, 47.48, -122.22, 47.75), ["a", "b", "c"], 10) == (elements, "c")
    with pytest.raises(RuntimeError, match="every Overpass instance failed"):
        fetch_osm(FakeClient({"a": FakeResponse(text="nope")}), (0, 0, 1, 1), ["a"], 10)


def test_official_geojson_rows():
    from scripts.build_safe_places import SEATTLE_OFFICIAL, geojson_rows

    fields = {key: f for key, _, _, _, f in SEATTLE_OFFICIAL}
    collection = {"features": [
        {"geometry": {"type": "Point", "coordinates": [-122.3, 47.6]},
         "properties": {"NAME": "Rainier CC", "ADDRESS": "4600 38th Ave S", "PHONE": "386-1919", "OPEN_": "Open"}},
        {"geometry": {"type": "Point", "coordinates": [-122.31, 47.61]},
         "properties": {"NAME": "Closed CC", "OPEN_": "Closed"}},
        {"geometry": {"type": "Polygon", "coordinates": []}, "properties": {"NAME": "Not a point"}},
    ]}
    rows = geojson_rows(collection, "seattle-community-centers", "community_centre",
                        fields["seattle-community-centers"])
    assert len(rows) == 1
    assert rows[0] | {"tags": None} == {
        "source": "seattle-community-centers", "source_ref": "Rainier CC", "kind": "community_centre",
        "name": "Rainier CC", "address": "4600 38th Ave S", "phone": "206-386-1919", "opening_hours": None,
        "capacity": None, "wheelchair": None, "tags": None, "lat": 47.6, "lng": -122.3}
    fire = geojson_rows({"features": [{"geometry": {"type": "Point", "coordinates": [-122.3, 47.6]},
                                       "properties": {"STNID": "SFD 10", "ADDRESS": "400 S Washington St"}}]},
                        "seattle-fire-stations", "fire_station", fields["seattle-fire-stations"])
    assert fire[0]["name"] == "Seattle Fire Station 10" and fire[0]["source_ref"] == "SFD 10"


def test_known_underground_stations_file():
    from scripts.build_safe_places import KNOWN_UNDERGROUND

    assert {"Westlake", "Capitol Hill", "University of Washington", "Symphony"} <= KNOWN_UNDERGROUND
    assert "Westlake Center" not in KNOWN_UNDERGROUND  # the monorail terminal
