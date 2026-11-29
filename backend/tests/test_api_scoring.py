"""Risk model, recommendation rules, trip planning and the /api/routes endpoints (all offline)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import routes as routes_api
from app.scoring import riskmodel, service
from app.scoring.recommend import RouteInput, recommend
from app.scoring.routing import decode_polyline6, distinct, similarity, via_points

from .conftest import HOT, FakeRouter, straight_route

CASES = json.loads((Path(__file__).parent / "fixtures" / "route-rules-cases.json").read_text())["cases"]
SAT_9PM = datetime(2026, 11, 28, 21, 0)
TUE_9AM = datetime(2026, 11, 24, 9, 0)
# Two ways from just south of the hot spot to just north of it: straight through, or around to the east.
A, B = (47.6040, -122.3422), (47.6150, -122.3422)
THROUGH = [A, HOT, B]
AROUND = [A, (47.6040, -122.3330), (47.6150, -122.3330), B]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_route_rules_shared_cases(case):
    routes = [RouteInput(r["id"], r["duration"], r["distance"], r["exposure"]) for r in case["routes"]]
    d = recommend(routes, case["mode"], case["preference"])
    if "recommendedId" in case["expect"]:
        assert d["recommendedId"] == case["expect"]["recommendedId"], d["explanation"]
    for text in case["expect"].get("explanationContains", []):
        assert text in d["explanation"]


def test_model_hot_spot_is_high_at_night_and_lower_in_the_morning(model):
    cell = riskmodel.GRID.cell(*HOT)
    night = model.intensity("walk", cell, 1, 21)
    morning = model.intensity("walk", cell, 0, 9)
    assert model.level("walk", night) == "high"
    assert night > 3 * morning
    assert model.score("walk", night) > model.score("walk", morning)
    assert model.intensity("walk", -1, 0, 9) == 0


def test_model_meta_and_notes(model):
    meta = model.meta()
    assert [l["key"] for l in meta["lenses"]] == ["walk", "park", "home"]
    walk = meta["lenses"][0]
    assert walk["redactedShare"] > 0.1 and walk["peakHour"]["weekend"] in (20, 21, 22, 23)
    assert meta["history"]["years"] == 2.0
    assert any("hides the location" in n for n in model.data_notes("walk"))


def test_route_exposure_through_the_hot_spot_is_worse(model):
    through = model.route_exposure(THROUGH, 300, SAT_9PM)
    around = model.route_exposure(AROUND, 420, SAT_9PM)
    assert through["exposure"] > around["exposure"] > 0
    assert through["hotspots"] and through["evidence"]["incidents"] > 0
    assert through["evidence"]["topOffenses"][0]["offense"] in {"Robbery", "Simple Assault", "Aggravated Assault"}
    assert all(len(s["coordinates"]) >= 2 for s in through["segments"])
    outside = model.route_exposure([(40.0, -100.0), (40.01, -100.0)], 300, SAT_9PM)
    assert outside["exposure"] is None


def test_plan_trip_recommends_the_detour_and_explains_it(model):
    router = FakeRouter([straight_route(THROUGH, 5), straight_route(AROUND, 6)])
    res = service.plan_trip(router, model, A, B, depart=SAT_9PM, safer_detour=False)
    best = res["routes"][0]
    assert res["recommendedId"] == best["id"] and best["role"] == "best"
    assert best["minutes"] == 6 and best["extraMinutes"] == 1
    assert "lower crime exposure" in res["explanation"]
    assert "Least crime exposure" in best["tags"]
    assert res["routes"][1]["tags"][:2] == ["Most exposed", "Fastest"]
    assert res["departure"]["dayType"] == "weekend" and res["dataNotes"]


def test_plan_trip_asks_for_a_safer_detour_around_hot_blocks(model):
    detour = straight_route(AROUND, 7, source="valhalla-safer")
    router = FakeRouter([straight_route(THROUGH, 5)], safer=detour)
    res = service.plan_trip(router, model, A, B, depart=SAT_9PM)
    assert router.avoid_calls and router.avoid_calls[0]  # avoided at least one hot block
    assert {r["source"] for r in res["routes"]} == {"osrm", "valhalla-safer"}
    safer = next(r for r in res["routes"] if r["source"] == "valhalla-safer")
    assert "Avoids the riskiest blocks" in safer["tags"]


def test_better_time_suggests_leaving_later_when_much_quieter(model):
    route = straight_route(THROUGH, 5)
    later = service.better_time(model, route, datetime(2026, 11, 28, 22, 30), "walk", "walk")
    assert later is None or later["exposureDropPercent"] >= 20
    points = service.timeline(model, route, SAT_9PM, "walk", "walk", hours=6, step_min=60)
    assert len(points) == 7 and points[0]["label"] == "9 pm"


def test_outside_seattle_is_rejected(model):
    with pytest.raises(service.TripError):
        service.plan_trip(FakeRouter([]), model, (40.0, -100.0), B)


def test_routing_helpers():
    assert decode_polyline6("_izlhA~rlgdF_{geC~ywl@") == [(38.5, -120.2), (40.7, -120.95)]
    r1, r2 = straight_route(THROUGH, 5), straight_route(THROUGH, 5.5)
    assert similarity(r1.coords, r2.coords) == 1.0
    assert len(distinct([r1, r2, straight_route(AROUND, 6)])) == 2
    left, right = via_points(A, B, 400)
    assert left[1] < A[1] < right[1] or right[1] < A[1] < left[1]


@pytest.fixture
def client(model, monkeypatch):
    router = FakeRouter([straight_route(THROUGH, 5), straight_route(AROUND, 6)])
    monkeypatch.setattr(routes_api, "get_router", lambda: router)
    return TestClient(app)


def test_routes_endpoint(client):
    body = {"from": {"lat": A[0], "lng": A[1]}, "to": {"lat": B[0], "lng": B[1]},
            "leaveAt": "2026-11-28T21:00", "saferDetour": False}
    r = client.post("/api/routes", json=body)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    data = r.json()
    assert len(data["routes"]) == 2 and data["routes"][0]["geometry"]["type"] == "LineString"
    assert data["departure"]["label"] == "9 pm" and data["model"]["version"] == riskmodel.MODEL_VERSION


@pytest.mark.parametrize("patch, status", [
    ({"leaveAt": "tonight"}, 422), ({"mode": "car"}, 422), ({"to": {"lat": 40.0, "lng": -100.0}}, 422),
    ({"lens": "boat"}, 422),
])
def test_routes_endpoint_validation(client, patch, status):
    body = {"from": {"lat": A[0], "lng": A[1]}, "to": {"lat": B[0], "lng": B[1]}, **patch}
    assert client.post("/api/routes", json=body).status_code == status


def test_timeline_meta_and_heatmap(client):
    body = {"from": {"lat": A[0], "lng": A[1]}, "to": {"lat": B[0], "lng": B[1]}, "leaveAt": "2026-11-28T18:00", "hours": 3}
    tl = client.post("/api/routes/timeline", json=body).json()
    assert len(tl["routes"]) == 2 and len(tl["routes"][0]["points"]) == 7
    assert client.get("/api/risk/meta").json()["model"] == riskmodel.MODEL_VERSION
    heat = client.get("/api/risk/heatmap", params={"lens": "walk", "dayType": "weekend", "hour": 21, "minLevel": "high"}).json()
    cells = {f["properties"]["cell"] for f in heat["features"]}
    assert riskmodel.GRID.cell(*HOT) in cells and all(f["properties"]["level"] == "high" for f in heat["features"])


def test_missing_data_gives_503(monkeypatch, tmp_path):
    monkeypatch.setenv("CRIMERADAR_APP_EXPORTS", str(tmp_path))
    riskmodel.reset()
    assert TestClient(app).get("/api/risk/meta").status_code == 503
    riskmodel.reset()


def test_parking_endpoint(model, geodata_dir):
    from .conftest import CENTER
    client = TestClient(app)
    body = {"near": {"lat": CENTER[0], "lng": CENTER[1]}, "arriveAt": "2026-11-28T18:30", "stayMinutes": 180}
    r = client.post("/api/parking", json=body)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    data = r.json()
    assert data["source"] == "osm-lots" and data["spots"] and data["leaveLabel"] == "9:30 pm"
    ids = [s["id"] for s in data["spots"]]
    assert ids == [f"P{i + 1}" for i in range(len(ids))]
    assert all(s["access"] not in ("private", "no") for s in data["spots"])
    far = client.post("/api/parking", json={**body, "near": {"lat": 40.0, "lng": -100.0}})
    assert far.status_code == 422


def test_parking_falls_back_to_street_blocks(model, empty_data_dir):
    from app.scoring.parking import find_parking
    res = find_parking(model, HOT, datetime(2026, 11, 28, 18, 30), 60)
    assert res["source"] == "street-blocks" and res["spots"][0]["type"] == "street"


def test_live_model_follows_the_newest_complete_data_and_reloads(exports_dir, tmp_path, monkeypatch):
    import shutil
    import pandas as pd
    folder = tmp_path / "exports"
    shutil.copytree(exports_dir, folder)
    monkeypatch.setenv("CRIMERADAR_APP_EXPORTS", str(folder))
    riskmodel.reset()
    first = riskmodel.get_model()
    assert first.window_end == datetime(2026, 11, 13)          # published Nov 27, minus 14 days
    assert riskmodel.get_model() is first                        # cached while the files don't change
    pd.DataFrame([{"window_start": datetime(2025, 12, 1), "window_end": datetime(2026, 12, 1),
                   "data_as_of": datetime(2026, 12, 20, 23, 0)}]).to_parquet(folder / "analysis_window.parquet")
    second = riskmodel.get_model()                               # the daily refresh wrote new files
    assert second is not first and second.window_end == datetime(2026, 12, 6)
    riskmodel.reset()


def test_a_slightly_safer_route_over_the_limit_is_not_called_the_lowest():
    """Seen live: R3 had less exposure but was over the time limit and under the 15% bar; the old
    explanation wrongly said the fastest route had the lowest exposure."""
    d = recommend([RouteInput("R1", 2040, 2500, 65.2), RouteInput("R2", 2280, 2700, 80.0),
                   RouteInput("R3", 2460, 2900, 58.0)], "walk", "balanced")
    assert d["recommendedId"] == "R1"
    assert "lowest crime exposure" not in d["explanation"]
    assert "over your limit" in d["explanation"] and "below the 15%" in d["explanation"]


def test_timeline_scores_the_same_routes_as_the_route_cards(client):
    body = {"from": {"lat": A[0], "lng": A[1]}, "to": {"lat": B[0], "lng": B[1]}, "leaveAt": "2026-11-28T21:00",
            "saferDetour": False, "hours": 2}
    cards = client.post("/api/routes", json=body).json()["routes"]
    tl = client.post("/api/routes/timeline", json=body).json()
    assert [r["id"] for r in tl["routes"]] == [c["id"] for c in cards]
    assert [r["minutes"] for r in tl["routes"]] == [c["minutes"] for c in cards]
    assert tl["routes"][0]["points"][0]["exposure"] == cards[0]["exposure"]


def test_most_exposed_is_never_a_route_below_the_pick(model):
    # the pick is the fastest and the others have LESS exposure (but too slow): nobody is "Most exposed"
    slow_but_calmer = [A, (47.6040, -122.3250), (47.6150, -122.3250), B]
    router = FakeRouter([straight_route(THROUGH, 5), straight_route(slow_but_calmer, 15)])
    res = service.plan_trip(router, model, A, B, depart=SAT_9PM, safer_detour=False)
    assert res["routes"][0]["id"] == res["fastestId"]
    assert all(r["role"] != "worst" for r in res["routes"])


def test_detour_tag_only_when_it_really_has_less_exposure(model):
    worse_detour = straight_route(THROUGH + [HOT, B], 6, source="valhalla-safer")
    router = FakeRouter([straight_route(AROUND, 5)], safer=worse_detour)
    res = service.plan_trip(router, model, A, B, depart=SAT_9PM)
    assert all("Avoids the riskiest blocks" not in r["tags"] for r in res["routes"])
