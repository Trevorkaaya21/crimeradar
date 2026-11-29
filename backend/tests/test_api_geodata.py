"""app.geodata: loading, the duplicate rule, place, parking and hazard-zone queries (offline fixtures)."""

from __future__ import annotations

import os

import pytest
from shapely.geometry import box

from app import geo, geodata

from .conftest import CENTER, PARKING, offset


def names(places):
    return [p.name for p in places]


def test_missing_files_mean_no_rows(empty_data_dir):
    assert geodata.available() == {"places": False, "parking": False, "zones": False, "footprints": False}
    assert geodata.places_in_bbox((-123, 47, -122, 48)) == ([], False)
    assert geodata.nearest_for_hazard(*CENTER, "earthquake") == []
    assert geodata.parking_near(*CENTER, 1000) == []
    assert geodata.zones_at(*CENTER) == []
    assert geodata.zone_footprint("liquefaction") is None
    assert geodata.sources() == [] and geodata.attribution(["zones"]) == ""


def test_files_load(geodata_dir):
    assert geodata.available() == {"places": True, "parking": True, "zones": True, "footprints": True}
    assert {s["key"] for s in geodata.sources(["places"])} == {"osm", "seattle-emergency-hubs"}
    line = geodata.attribution(["places"])
    assert line.startswith(geodata.OSM_ATTRIBUTION) and "City of Seattle Open Data" in line


def test_osm_duplicates_of_official_places_are_hidden(geodata_dir):
    shown = names(geodata.all_places())
    assert "Plaza assembly point" not in shown       # assembly point 100 m from an official hub
    assert "West Precinct (OSM)" not in shown        # OSM police 120 m from the official precinct
    assert {"Park assembly point", "Harbor patrol", "Center Emergency Hub", "Seattle Police West Precinct"} <= set(shown)


def test_ids_are_stable_and_safe_for_javascript(geodata_dir):
    from scripts.common import stable_id

    hub = next(p for p in geodata.all_places() if p.source_ref == "hub-1")
    assert hub.place_id == stable_id("seattle-emergency-hubs", "hub-1") < 2 ** 53


def test_places_in_bbox(geodata_dir):
    (s, w), (n, e) = offset(-2000, -2000), offset(2000, 2000)
    places, truncated = geodata.places_in_bbox((w, s, e, n))
    assert not truncated
    assert "Night shelter" not in names(places)      # social_shelter only by name
    assert "Far shelter" not in names(places)        # outside the box
    assert names(places)[0] == "Center Emergency Hub"  # closest to the box center first
    d = [geo.haversine(CENTER, (p.lat, p.lng)) for p in places]
    assert d == sorted(d)
    only, _ = geodata.places_in_bbox((w, s, e, n), kinds=["social_shelter", "police"])
    assert {p.kind for p in only} == {"social_shelter", "police"}
    capped, truncated = geodata.places_in_bbox((w, s, e, n), limit=2)
    assert len(capped) == 2 and truncated


def test_places_near(geodata_dir):
    near = geodata.places_near(*CENTER, 700)
    assert [p.distance_m for p in near] == sorted(p.distance_m for p in near)
    assert all(p.distance_m <= 700 for p in near)
    assert names(near) == ["Center Emergency Hub", "Westlake", "Seattle Police West Precinct", "Harbor patrol"]
    assert near[0].as_json()["distanceM"] == 0


def assert_rank_then_distance(places, kinds):
    near = [p for p in places if p.distance_m <= geodata.PREFERRED_RADIUS_M]
    far = places[len(near):]
    assert all(p.distance_m > geodata.PREFERRED_RADIUS_M for p in far), "close places come first"
    keys = [(kinds.index(p.kind), p.distance_m) for p in near]
    assert keys == sorted(keys)
    assert [p.distance_m for p in far] == sorted(p.distance_m for p in far)


@pytest.mark.parametrize("hazard", geodata.HAZARD_KEYS)
def test_nearest_orders_by_rank_then_distance(geodata_dir, hazard):
    kinds = list(geodata.HAZARD_PLACE_KINDS[hazard])
    places = geodata.nearest_for_hazard(*CENTER, hazard, limit=10)
    assert all(p.kind in kinds for p in places)
    assert_rank_then_distance(places, kinds)


def test_nearest_examples(geodata_dir):
    crime = geodata.nearest_for_hazard(*CENTER, "crime", limit=5)
    assert names(crime) == ["Seattle Police West Precinct", "Harbor patrol", "Fire Station 2", "General Hospital"][:4]
    quake = geodata.nearest_for_hazard(*CENTER, "earthquake", limit=3)
    # the assembly point 1 km away beats the hub next door: better rank within 2 km
    assert names(quake) == ["Park assembly point", "Center Emergency Hub", "General Hospital"]
    conflict = geodata.nearest_for_hazard(*CENTER, "conflict", limit=2)
    assert names(conflict) == ["Westlake", "General Hospital"]


def test_nearest_without_hazard_is_by_distance(geodata_dir):
    places = geodata.nearest_for_hazard(*CENTER, limit=20)
    d = [p.distance_m for p in places]
    assert d == sorted(d) and "Night shelter" not in names(places)
    asked = geodata.nearest_for_hazard(*CENTER, kinds=["social_shelter"], limit=3)
    assert names(asked) == ["Night shelter"]


def test_nearest_kinds_narrow_the_hazard(geodata_dir):
    places = geodata.nearest_for_hazard(*CENTER, "crime", kinds=["hospital", "police", "shelter"], limit=10)
    assert [p.kind for p in places] == ["police", "police", "hospital"]


def test_nearest_falls_back_when_nothing_is_close(geodata_dir):
    far_point = offset(0, -9000)
    places = geodata.nearest_for_hazard(*far_point, "earthquake", limit=3)
    assert len(places) == 3 and all(p.distance_m > geodata.PREFERRED_RADIUS_M for p in places)
    assert [p.distance_m for p in places] == sorted(p.distance_m for p in places)


def test_nearest_distance_is_straight_line(geodata_dir):
    for p in geodata.nearest_for_hazard(*CENTER, limit=5):
        assert p.distance_m == pytest.approx(geo.haversine(CENTER, (p.lat, p.lng)), rel=1e-6, abs=0.01)


def test_unknown_hazard_or_kind(geodata_dir):
    with pytest.raises(ValueError):
        geodata.nearest_for_hazard(*CENTER, "zombies")
    with pytest.raises(ValueError):
        geodata.places_near(*CENTER, 100, kinds=["castle"])


def test_parking_near(geodata_dir):
    lots = geodata.parking_near(*CENTER, 1000)
    assert [lot.name for lot in lots] == ["Market garage", None]
    assert lots[0].distance_m == pytest.approx(200, abs=1)
    assert lots[0].as_json() | {"lat": 0, "lng": 0} == {
        "id": lots[0].parking_id, "name": "Market garage", "parking": "multi-storey", "capacity": 400, "fee": "yes",
        "access": "yes", "lat": 0, "lng": 0, "distanceM": 200}
    assert len(geodata.parking_near(*CENTER, 10_000)) == len(PARKING)


def test_zones_at_point(geodata_dir):
    here = geodata.zones_at(*CENTER)
    assert [z.kind for z in here] == ["liquefaction"]
    tsunami = geodata.zones_at(*offset(-500, 0), hazard="tsunami")
    assert [z.level for z in tsunami] == ["low", "high"]  # low to high, as drawn on the map
    assert geodata.zones_at(*offset(-500, 0), hazard="tsunami", levels=["high"])[0].level == "high"
    assert geodata.zones_at(*offset(-500, 0), hazard="heat") == []  # no zones for this hazard


def test_zones_follow_hazard_kinds(geodata_dir):
    everything = geodata.zones_in_bbox((-123, 47, -122, 48))
    assert len(everything) == 6
    quake = geodata.zones_in_bbox((-123, 47, -122, 48), hazard="earthquake")
    assert {z.kind for z in quake} == {"liquefaction", "landslide"}
    flood = geodata.zones_in_bbox((-123, 47, -122, 48), hazard="flood")
    assert {z.kind for z in flood} == {"flood_zone", "landslide"}
    fema = geodata.zones_in_bbox((-123, 47, -122, 48), sources=["fema-nfhl"])
    assert [z.source for z in fema] == ["fema-nfhl"]


def test_zones_along_a_line(geodata_dir):
    line = [offset(-1500, 0), offset(1500, 0)]  # west to east through the center
    kinds = {z.kind for z in geodata.zones_along(line)}
    assert kinds == {"tsunami_inundation", "liquefaction", "landslide"}
    assert geodata.zones_along([offset(0, 3000)])[0].kind == "flood_zone"


def test_zone_feature_and_footprint(geodata_dir):
    z = geodata.zones_at(*CENTER)[0]
    feature = z.as_feature(0.00005, hazard="earthquake")
    assert feature["geometry"]["type"] == "MultiPolygon"
    assert feature["properties"] == {"id": z.zone_id, "hazard": "earthquake", "kind": "liquefaction",
                                     "level": "high", "name": z.name, "source": "seattle-eca-liquefaction"}
    assert z.properties == {"ref": "3"}
    footprint = geodata.zone_footprint("tsunami_inundation")
    assert footprint.geom_type == "MultiPolygon"
    assert footprint.contains(box(*offset(-900, -400)[::-1], *offset(-100, 400)[::-1]))


def test_reloads_when_a_file_changes(geodata_dir):
    from scripts.common import write_parking

    assert len(geodata.parking_near(*CENTER, 10_000)) == 3
    write_parking(PARKING[:1], geodata_dir)
    path = geodata_dir / geodata.PARKING_FILE
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))  # make sure the mtime moves
    assert len(geodata.parking_near(*CENTER, 10_000)) == 1
