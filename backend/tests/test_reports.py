"""Crime reports from users and the live feed: posting, photos without metadata, marks, removal, expiry,
rate limits, and how a live crime near a route changes the recommendation."""

from __future__ import annotations

import base64
import io
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app import alerts_store, live, reports_store
from app.alerts_store import AlertStore
from app.reports_store import ReportStore
from app.routers import reports

PIKE = (47.6094, -122.3414)


@pytest.fixture
def store(tmp_path, monkeypatch):
    s = ReportStore(tmp_path)
    monkeypatch.setattr(reports_store, "STORE", s)
    monkeypatch.setattr(alerts_store, "STORE", AlertStore())
    return s


@pytest.fixture
def client(store):
    api = FastAPI()
    api.include_router(reports.router, prefix="/api")
    return TestClient(api)


def photo_with_gps() -> str:
    img = Image.new("RGB", (2000, 1500), (180, 40, 40))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"                # camera make
    exif[0x8825] = {1: "N", 2: (47.0, 36.0, 34.0)}  # GPS info
    out = io.BytesIO()
    img.save(out, "JPEG", exif=exif)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def post(client, **extra):
    body = {"type": "robbery", "lat": PIKE[0], "lng": PIKE[1], "place": "1st Ave & Pike St",
            "story": "Two people took a phone and ran north.", "avoid": True, "reporter": "admin", **extra}
    return client.post("/api/reports", json=body)


def test_post_and_list(client):
    r = post(client)
    assert r.status_code == 201
    body = r.json()
    rep, token = body["report"], body["deleteToken"]
    assert rep["typeLabel"] == "Robbery or mugging" and rep["avoid"] and rep["reporter"] == "admin"
    assert rep["photoUrl"] is None and len(token) > 10
    listed = client.get("/api/reports").json()
    assert [x["id"] for x in listed["reports"]] == [rep["id"]] and listed["keepHours"] == 24
    assert "tokenHash" not in listed["reports"][0] and listed["reports"][0]["flags"] == 0


def test_photo_is_resized_and_loses_its_metadata(client):
    rep = post(client, photo=photo_with_gps()).json()["report"]
    r = client.get(rep["photoUrl"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    img = Image.open(io.BytesIO(r.content))
    assert max(img.size) == 1280
    assert len(img.getexif()) == 0  # no GPS, no camera


@pytest.mark.parametrize("photo", ["data:text/plain;base64,aGVsbG8=", "data:image/png;base64,bm90IGFuIGltYWdl", "not a data url"])
def test_bad_photos_are_refused(client, photo):
    assert post(client, photo=photo).status_code == 422


def test_bad_reports_are_refused(client):
    assert post(client, type="jaywalking").status_code == 422
    assert post(client, lat=40.7, lng=-74.0).status_code == 422       # New York
    assert post(client, story="x" * 2001).status_code == 422


def test_three_marks_hide_a_report(client, store):
    rid = post(client).json()["report"]["id"]
    for i, expected in enumerate([1, 2, 3], start=1):
        store.recent.clear()
        r = client.post(f"/api/reports/{rid}/flag", headers={"x-forwarded-for": f"10.0.0.{i}"}).json()
        assert r["flags"] == expected
    assert r["hidden"] and client.get("/api/reports").json()["reports"] == []
    # The same device marking twice counts once.
    rid2 = post(client).json()["report"]["id"]
    for _ in range(3):
        r = client.post(f"/api/reports/{rid2}/flag", headers={"x-forwarded-for": "10.0.0.9"}).json()
    assert r == {"flags": 1, "hidden": False}


def test_only_the_poster_can_remove(client):
    body = post(client).json()
    rid = body["report"]["id"]
    assert client.post(f"/api/reports/{rid}/remove", json={"token": "wrong-token-123"}).status_code == 404
    assert client.post(f"/api/reports/{rid}/remove", json={"token": body["deleteToken"]}).json() == {"removed": True}
    assert client.get("/api/reports").json()["reports"] == []


def test_rate_limit(client):
    codes = [post(client).status_code for _ in range(6)]
    assert codes == [201] * 5 + [429]


def test_reports_expire_and_survive_a_restart(store, tmp_path):
    now = datetime(2026, 12, 3, 20, 0, tzinfo=timezone.utc)
    rep, _ = store.add(kind="theft", lat=PIKE[0], lng=PIKE[1], place=None, story="", avoid=False, reporter=None,
                       photo=None, client="a", now=now)
    again = ReportStore(tmp_path)
    assert [r["id"] for r in again.active(now + timedelta(hours=23))] == [rep["id"]]
    assert again.active(now + timedelta(hours=25)) == []
    assert rep["reporter"] == "A CrimeRadar user"


def test_live_feed_shape(client):
    post(client)
    body = client.get("/api/live").json()
    assert set(body) == {"reports", "dispatches", "police", "sources", "updatedAt"}
    assert len(body["reports"]) == 1 and body["dispatches"] == [] and body["police"] == []


def test_live_feed_dispatch_kinds():
    s = AlertStore()
    now = datetime.now(timezone.utc)
    s.upsert_calls([
        {"source_call_id": "F1", "call_time": now - timedelta(minutes=10), "call_type": "Scenes Of Violence 7", "lat": 47.61, "lng": -122.34, "hidden": False},
        {"source_call_id": "F2", "call_time": now - timedelta(minutes=20), "call_type": "Aid Response", "lat": 47.61, "lng": -122.34, "hidden": True},
        {"source_call_id": "F3", "call_time": now - timedelta(minutes=30), "call_type": "Auto Fire Alarm", "lat": 47.61, "lng": -122.34, "hidden": False},
        {"source_call_id": "F4", "call_time": now - timedelta(minutes=40), "call_type": "MVI - Motor Vehicle Incident", "lat": 47.62, "lng": -122.33, "hidden": False},
        {"source_call_id": "F5", "call_time": now - timedelta(hours=5), "call_type": "Rubbish Fire", "lat": 47.62, "lng": -122.33, "hidden": False},
    ])
    old = alerts_store.STORE
    alerts_store.STORE = s
    try:
        got = [(d["id"], d["kind"]) for d in live.dispatches(now)]
    finally:
        alerts_store.STORE = old
    assert got == [("fire-F1", "crime"), ("fire-F4", "traffic")]


# ---- live crimes change the route advice ---------------------------------------------------------

def plan(two_clean=True):
    def route(rid, role, lng, minutes, exposure):
        return {"id": rid, "role": role, "tags": ["Recommended" if role == "best" else "Moderate"],
                "durationS": minutes * 60, "exposure": exposure, "withinLimit": True,
                "geometry": {"type": "LineString", "coordinates": [[lng, 47.600], [lng, 47.620]]}}
    routes = [route("R1", "best", -122.340, 20, 1.0), route("R2", "mid", -122.330, 23, 1.4)]
    if not two_clean:
        routes[1]["withinLimit"] = False
    return {"recommendedId": "R1", "explanation": "The fastest route also has the lowest crime exposure.", "routes": routes}


NOW = datetime(2026, 12, 3, 20, 0, tzinfo=timezone.utc)
CRIME_ON_R1 = [{"id": "a", "source": "report", "label": "Robbery or mugging", "lat": 47.610, "lng": -122.3401,
                "time": (NOW - timedelta(minutes=12)).isoformat(), "avoid": True}]


def test_a_live_crime_on_the_recommended_route_switches_it():
    out = live.apply_to_plan(plan(), NOW, CRIME_ON_R1)
    assert out["recommendedId"] == "R2" and out["routes"][0]["id"] == "R2"
    r1 = next(r for r in out["routes"] if r["id"] == "R1")
    r2 = next(r for r in out["routes"] if r["id"] == "R2")
    assert r1["live"][0]["minutesAgo"] == 12 and r1["live"][0]["distanceM"] < 10 and r2["live"] == []
    assert (r1["role"], r2["role"]) == ("mid", "best") and "Avoids a live report" in r2["tags"]
    assert out["explanation"] == out["liveNote"] == "Switched to R2: robbery or mugging was reported 12 min ago on R1. R2 avoids it and adds 3 min."


def test_a_route_around_the_crime_wins_even_over_the_time_limit():
    out = live.apply_to_plan(plan(two_clean=False), NOW, CRIME_ON_R1)
    assert out["recommendedId"] == "R2"
    assert out["liveNote"].endswith("adds 3 min, more than your usual limit, because the faster way passes the report.")


def test_no_route_around_the_crime_only_warns():
    p = plan()
    p["routes"][1]["geometry"]["coordinates"] = [[-122.3401, 47.600], [-122.3401, 47.620]]  # R2 passes it too
    out = live.apply_to_plan(p, NOW, CRIME_ON_R1)
    assert out["recommendedId"] == "R1" and "no route around it was found" in out["liveNote"]


def test_live_crimes_become_areas_to_avoid():
    from app.scoring.service import live_rings
    start, end = (47.600, -122.340), (47.620, -122.340)
    rings = live_rings([(47.610, -122.340), (47.6003, -122.340)], start, end)  # the second is at the start
    assert len(rings) == 1 and rings[0][0] == rings[0][-1]
    lats = [p[0] for p in rings[0]]
    assert 100 < (max(lats) - min(lats)) * 110_540 < 140


def test_a_crime_where_the_trip_starts_only_warns():
    at_start = [{**CRIME_ON_R1[0], "lat": 47.6005, "lng": -122.3400}]
    out = live.apply_to_plan(plan(), NOW, at_start)
    assert out["recommendedId"] == "R1" and out["routes"][0]["live"][0]["atEnd"]
    assert out["liveNote"] == "Robbery or mugging was reported 12 min ago near where you start or arrive. Take care there."


def test_a_crime_far_from_every_route_changes_nothing():
    far = [{**CRIME_ON_R1[0], "lng": -122.30}]
    out = live.apply_to_plan(plan(), NOW, far)
    assert out["recommendedId"] == "R1" and out["liveNote"] is None and all(r["live"] == [] for r in out["routes"])
