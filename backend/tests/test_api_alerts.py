"""Alerts: feed parsers and rules (fixture payloads), the in-memory store and refresher (mocked HTTP),
and the alerts API. Nothing here touches the network."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import alerts_rules, alerts_store
from app import alerts_sources as src
from app.alerts_rules import (
    hide_call,
    incident_hazard,
    is_survival,
    quake_radius_km,
    quake_severity,
    resolve_hazard,
)
from app.alerts_store import AlertStore, Feed
from app.main import app
from app.privacy import redact

FIXTURES = Path(__file__).parent / "fixtures" / "alerts"
UTC = timezone.utc


def load(name: str):
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture(autouse=True)
def no_classifier(monkeypatch):
    """Parsers run without the trained classifier unless a test installs a fake one."""
    monkeypatch.setattr(alerts_rules, "_classifier", None)


# ---- hazard resolution -----------------------------------------

def test_hazard_from_code_then_event_name():
    assert resolve_hazard(["FFW"], "Flash Flood Warning") == ("flood", "source", None)
    assert resolve_hazard(["MAW"], "Special Marine Warning") == ("storm", "source", None)
    assert resolve_hazard(["LAE"], "Local Area Emergency", "gas leak") == ("other", "source", None)
    assert resolve_hazard([], "Dense Fog Advisory", "fog") == ("other", "none", None)


def test_classifier_hook_used_only_without_a_specific_code():
    calls = []

    def fake(text):
        calls.append(text)
        return {"hazard": "hazmat", "confidence": 0.91}

    assert resolve_hazard(["LAE"], "Local Area Emergency", "gas leak, evacuate", classifier=fake) == \
        ("hazmat", "model", 0.91)
    assert resolve_hazard(["EQW"], "Earthquake Warning", "shaking", classifier=fake) == \
        ("earthquake", "source", None)
    assert calls == ["gas leak, evacuate"]


def test_classifier_low_confidence_or_failure_falls_back():
    assert resolve_hazard(["CEM"], "Civil Emergency Message", "text",
                          classifier=lambda t: {"hazard": "flood", "confidence": 0.2}) == ("other", "source", None)
    assert resolve_hazard([], "Something", "text",
                          classifier=lambda t: {"hazard": "not-a-key", "confidence": 0.99}) == ("other", "none", None)

    def broken(_):
        raise RuntimeError("model file missing")

    assert resolve_hazard([], "Something", "text", classifier=broken) == ("other", "none", None)


# ---- survival rule and earthquakes --------------------------------

@pytest.mark.parametrize("severity,urgency,status,expected", [
    ("Extreme", "Immediate", "Actual", True),
    ("Severe", "Expected", "Actual", True),
    ("Severe", "Future", "Actual", False),
    ("Moderate", "Immediate", "Actual", False),
    ("Extreme", "Immediate", "Exercise", False),
    ("Severe", "Past", "Actual", False),
])
def test_survival_rule(severity, urgency, status, expected):
    assert is_survival({"severity": severity, "urgency": urgency, "status": status}) is expected


def test_quake_severity_and_radius():
    assert [quake_severity(m) for m in (6.0, 5.2, 4.0, 3.9, None)] == \
        ["Extreme", "Severe", "Moderate", "Minor", "Unknown"]
    radii = [quake_radius_km(m) for m in (2.5, 4, 5, 6, 7, 9.5)]
    assert radii == sorted(radii)
    assert 2 < radii[0] < 4 and 40 < radii[2] < 60 and radii[-1] == 1000


# ---- NWS ---------------------------------------------------------

def test_parse_nws():
    rows = src.parse_nws(load("nws_alerts.json"), feed="area=WA")
    by_event = {r["event"]: r for r in rows}
    assert "Test Message" not in by_event  # Test status / TST code skipped
    assert len(rows) == 5

    ffw = by_event["Flash Flood Warning"]
    assert (ffw["hazard"], ffw["classified_by"], ffw["event_code"]) == ("flood", "source", "FFW")
    assert ffw["geometry"]["type"] == "Polygon"
    assert ffw["refs"] == ["urn:oid:2.49.0.1.840.0.test-ffw-old.001.1"]
    assert ffw["msg_type"] == "Update" and ffw["sender"] == "NWS Seattle WA"
    assert ffw["expires"] == datetime(2026, 11, 20, 5, 15, tzinfo=UTC)
    assert ffw["feed"] == "area=WA" and ffw["source"] == "nws"

    wsw = by_event["Winter Storm Warning"]
    assert wsw["geometry"] is None and len(wsw["zones"]) == 2
    assert wsw["hazard"] == "winter"
    assert wsw["headline"] == "WINTER STORM WARNING IN EFFECT FROM 4 AM THURSDAY"  # NWSheadline fallback

    smw = by_event["Special Marine Warning"]
    assert smw["hazard"] == "storm" and smw["event_code"] == "MAW"  # SAME 'NWS' is ignored

    fog = by_event["Dense Fog Advisory"]
    assert (fog["hazard"], fog["classified_by"]) == ("other", "none")

    cancel = [r for r in rows if r["msg_type"] == "Cancel"][0]
    assert cancel["refs"] == ["urn:oid:2.49.0.1.840.0.test-flw.001.1"]


def test_parse_nws_uses_classifier_when_installed(monkeypatch):
    monkeypatch.setattr(alerts_rules, "_classifier", lambda text: {"hazard": "air_quality", "confidence": 0.7})
    fog = [r for r in src.parse_nws(load("nws_alerts.json"), "area=WA") if r["event"] == "Dense Fog Advisory"][0]
    assert (fog["hazard"], fog["classified_by"], fog["confidence"]) == ("air_quality", "model", 0.7)


def test_parse_zone_keeps_polygons_only():
    feature = {"properties": {"id": "WAZ567", "type": "public", "name": "Cascades", "state": "WA"},
               "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}}
    zone = src.parse_zone("https://api.weather.gov/zones/forecast/WAZ567", feature)
    assert zone["zone_id"] == "WAZ567" and zone["geometry"]["type"] == "Polygon"
    empty = src.parse_zone("https://api.weather.gov/zones/forecast/PZZ999", None)
    assert empty["zone_id"] == "PZZ999" and empty["geometry"] is None


# ---- USGS ----------------------------------------------------------

def test_parse_usgs():
    collection = load("usgs_quakes.json")
    first_origin = datetime.fromtimestamp(1795136400, tz=UTC)
    rows = src.parse_usgs(collection, now=first_origin + timedelta(hours=1))
    assert [r["source_id"] for r in rows] == ["uw00000001", "us00000002", "nc00000003"]  # quarry blast dropped

    big, mid, small = rows
    assert (big["hazard"], big["severity"], big["urgency"]) == ("earthquake", "Extreme", "Immediate")
    assert big["magnitude"] == 6.4 and big["radius_km"] > 200
    assert big["point"] == (-122.1, 47.7) and big["geometry"] is None
    assert big["expires"] == first_origin + timedelta(hours=72)
    assert "tsunami" in big["description"] and big["instruction"]
    assert (mid["severity"], mid["urgency"]) == ("Moderate", "Past")  # 10 h before `now`
    assert (small["severity"], small["instruction"]) == ("Minor", None)
    assert small["expires"] - small["sent"] == timedelta(hours=24)


# ---- IPAWS ---------------------------------------------------------

def test_parse_ipaws():
    rows = src.parse_ipaws(load("ipaws_alerts.json")["IpawsArchivedAlerts"])
    by_id = {r["source_id"]: r for r in rows}
    assert set(by_id) == {"test-ipaws-lae-1", "test-ipaws-cdw-1"}  # NWS copy and monthly test skipped

    lae = by_id["test-ipaws-lae-1"]
    assert lae["headline"] == "Example Alert: Gas leak on Main St. Evacuate now."  # English info, CMAM fallback
    assert lae["description"].startswith("Example Alert: A natural gas leak")
    assert (lae["hazard"], lae["classified_by"]) == ("other", "source")  # LAE: the text decides
    assert lae["geometry"]["type"] == "Polygon" and lae["instruction"] is None
    assert lae["sender"] == "Example County Emergency Management"
    assert "originalMessage" not in lae["raw"] and "searchGeometry" not in lae["raw"]

    cdw = by_id["test-ipaws-cdw-1"]
    assert (cdw["hazard"], cdw["severity"], cdw["msg_type"]) == ("conflict", "Extreme", "Update")
    assert cdw["geometry"]["type"] == "Polygon"  # from searchGeometry: the area has geocodes only
    assert cdw["refs"] == ["test-ipaws-cdw-0"]


# ---- Seattle Fire --------------------------------------------------------

def test_parse_seattle_fire():
    calls = src.parse_seattle_fire(load("seattle_fire.json"))
    assert [c["source_call_id"] for c in calls] == [f"FTEST000{i}" for i in range(1, 7)]
    first = calls[0]
    assert first["call_time"].astimezone(UTC) == datetime(2026, 11, 20, 3, 19, tzinfo=UTC)  # PST = UTC-8
    summer = calls[4]
    assert summer["call_time"].astimezone(UTC) == datetime(2026, 7, 4, 19, 0, tzinfo=UTC)  # PDT = UTC-7
    assert calls[5]["lat"] is None
    assert [c["hidden"] for c in calls] == [True, False, False, False, False, False]


@pytest.mark.parametrize("call_type,hazard", [
    ("Hazardous Mat- Spill-Leak", "hazmat"), ("Natural Gas Leak Major", "hazmat"),
    ("Brush Fire Freeway", "wildfire"), ("Water Rescue Response", "flood"),
    ("Scenes Of Violence 7", "crime"), ("Fire in Building", "other"), ("Car Fire", "other"), (None, "other"),
])
def test_incident_hazard(call_type, hazard):
    assert incident_hazard(call_type) == hazard


def test_hidden_calls():
    assert all(hide_call(t) for t in ("Aid Response", "Medic Response- Overdose", "Low Acuity Response",
                                      "TEST - MIS TEST", "Trans to AMR", "Med Resp- 6 Mem. Rule Freeway"))
    assert not any(hide_call(t) for t in ("Fire in Building", "MVI - Motor Vehicle Incident",
                                          "Scenes Of Violence Aid", "Multiple Casualty Incident"))


def test_access_log_redacts_location():
    assert redact("/api/alerts/active?lat=47.61&lng=-122.33") == "/api/alerts/active?lat=[redacted]&lng=[redacted]"
    record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                               ("127.0.0.1:5000", "GET", "/api/alerts/active?lng=1.5&lat=2.5", "1.1", 200), None)
    for f in logging.getLogger("uvicorn.access").filters:
        f.filter(record)
    assert "1.5" not in record.getMessage() and "2.5" not in record.getMessage()


# ---- the store and the API ---------------------------------------------
# Test rows sit in the middle of the Pacific (around 0.5 N, 150.5 W).

LAT, LNG = 0.5, -150.5
ZONE_URL = "https://api.weather.gov/zones/forecast/TEST1"


def square(lng: float, lat: float, half: float) -> dict:
    return {"type": "Polygon", "coordinates": [[[lng - half, lat - half], [lng + half, lat - half],
                                                [lng + half, lat + half], [lng - half, lat + half],
                                                [lng - half, lat - half]]]}


def make_row(source_id: str, **overrides) -> dict:
    now = datetime.now(UTC)
    row = {
        "source": "nws", "source_id": source_id, "feed": "test", "event": "Test event",
        "event_code": None, "hazard": "other", "classified_by": "source", "confidence": None,
        "severity": "Moderate", "urgency": "Expected", "certainty": "Likely", "status": "Actual",
        "msg_type": "Alert", "headline": "headline", "description": "description", "instruction": None,
        "area_desc": "Test area", "sender": "Test sender", "sent": now - timedelta(minutes=30),
        "effective": now - timedelta(minutes=30), "onset": now - timedelta(minutes=30),
        "expires": now + timedelta(hours=2), "ends": None, "url": None, "magnitude": None,
        "radius_km": None, "geometry": None, "zones": None, "point": None, "refs": [], "raw": {},
    }
    row.update(overrides)
    return row


def call(call_id: str, call_type: str, minutes: int, east: float) -> dict:
    return {"source_call_id": call_id, "call_time": datetime.now(UTC) - timedelta(minutes=minutes),
            "call_type": call_type, "lat": LAT, "lng": LNG + east, "hidden": hide_call(call_type)}


def build_store() -> AlertStore:
    store = AlertStore()
    now = datetime.now(UTC)
    store.upsert_alerts([
        make_row("flood", event="Flash Flood Warning", hazard="flood", severity="Severe", urgency="Immediate",
                 geometry=square(LNG, LAT, 0.2), instruction="Move to higher ground now."),
        make_row("wind", event="Wind Advisory", hazard="storm", severity="Moderate",
                 onset=now - timedelta(hours=1), geometry=square(LNG, LAT, 0.5)),
        make_row("expired", event="Old Warning", severity="Extreme", urgency="Immediate",
                 expires=now - timedelta(minutes=5), geometry=square(LNG, LAT, 0.5)),
        make_row("exercise", event="Exercise Warning", status="Exercise", severity="Extreme",
                 urgency="Immediate", geometry=square(LNG, LAT, 0.5)),
        make_row("old", event="Flood Warning", hazard="flood", geometry=square(LNG, LAT, 0.5)),
        make_row("zoned", event="Winter Storm Warning", hazard="winter", zones=[ZONE_URL]),
        make_row("quake-near", source="usgs", event="Earthquake", hazard="earthquake", severity="Severe",
                 urgency="Past", magnitude=5.2, radius_km=quake_radius_km(5.2),
                 sent=now - timedelta(minutes=10), effective=now - timedelta(minutes=10),
                 onset=now - timedelta(minutes=10), point=(LNG + 0.45, LAT)),  # ~50 km east, radius ~63 km
        make_row("quake-far", source="usgs", event="Earthquake", hazard="earthquake", severity="Minor",
                 magnitude=3.0, radius_km=quake_radius_km(3.0), point=(LNG + 1.0, LAT)),
    ])
    # An update that supersedes the "old" flood warning.
    store.upsert_alerts([make_row("update", event="Flood Statement", hazard="flood", msg_type="Update",
                                  refs=["old"], geometry=square(LNG + 5, LAT, 0.1))])
    store.mark_expired()
    # Zone shape already cached: the fill step needs no network.
    store.set_zone({"zone_url": ZONE_URL, "zone_id": "TEST1", "geometry": square(LNG, LAT, 0.3)})
    store.fill_zone_geometries()
    store.upsert_calls([call("FTESTA1", "Hazardous Mat- Spill-Leak", 10, 0.002),
                        call("FTESTA2", "Aid Response", 5, 0.001),
                        call("FTESTA3", "Fire in Building", 180, 0.001),
                        call("FTESTA4", "Brush Fire", 20, 0.05)])
    store.record_status("nws", True, count=7, newest=now)
    return store


@pytest.fixture(scope="module")
def store():
    return build_store()


@pytest.fixture
def client(store, monkeypatch):
    monkeypatch.setattr(alerts_store, "STORE", store)
    return TestClient(app)


def test_lifecycle_in_store(store):
    ended = {a["source_id"]: a["end_reason"] for a in store.alerts.values() if a["ended_at"] is not None}
    assert ended == {"expired": "expired", "old": "superseded"}
    assert store.alerts[("nws", "zoned")]["geom_source"] == "zones"


def test_gone_reopen_cancel_and_prune():
    s = AlertStore()
    s.upsert_alerts([make_row("a", feed="area=WA"), make_row("b", feed="area=WA"), make_row("c", feed="other")])
    assert s.mark_gone("nws", "area=WA", ["a"]) == 1  # b left the feed; c is from another feed
    assert s.alerts[("nws", "b")]["end_reason"] == "gone"
    s.upsert_alerts([make_row("b", feed="area=WA")])  # came back
    assert s.alerts[("nws", "b")]["ended_at"] is None
    s.upsert_alerts([make_row("a-cancel", feed="area=WA", msg_type="Cancel", refs=["a"])])
    assert s.alerts[("nws", "a")]["end_reason"] == "cancelled"
    assert s.alerts[("nws", "a-cancel")]["end_reason"] == "cancelled"
    # A cancelled alert seen again in the feed stays ended (only 'gone' reopens).
    s.upsert_alerts([make_row("a", feed="area=WA")])
    assert s.alerts[("nws", "a")]["end_reason"] == "cancelled"
    # Ended alerts are dropped a day after they were last fetched; open ones stay.
    s.prune(now=datetime.now(UTC) + timedelta(days=1, minutes=1))
    assert set(k[1] for k in s.alerts) == {"b", "c"}


def test_geometry_from_update_kept_when_message_has_none():
    s = AlertStore()
    s.upsert_alerts([make_row("x", geometry=square(LNG, LAT, 0.1))])
    s.upsert_alerts([make_row("x", geometry=None)])
    assert s.alerts[("nws", "x")]["geom"] is not None and s.alerts[("nws", "x")]["geom_source"] == "alert"


def test_active_alerts_for_point(client):
    r = client.post("/api/alerts/active", json={"lat": LAT, "lng": LNG})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["location"] == {"lat": LAT, "lng": LNG}
    events = [a["event"] for a in body["alerts"]]
    # Severe first (flood, then the earthquake by onset), then Moderate; expired, exercise and superseded left out.
    assert events[:2] == ["Flash Flood Warning", "Earthquake"]
    assert set(events) == {"Flash Flood Warning", "Earthquake", "Wind Advisory", "Winter Storm Warning"}
    assert body["survival"] is True and body["topHazard"] == "flood"
    assert body["updatedAt"]

    flood = body["alerts"][0]
    assert set(flood) == {"id", "source", "event", "hazard", "hazardLabel", "severity", "urgency", "certainty",
                          "headline", "description", "instruction", "areaDesc", "sender", "effective",
                          "expires", "url", "magnitude", "distanceKm"}
    assert flood["hazardLabel"] == "Flood" and flood["distanceKm"] == 0
    assert isinstance(flood["id"], int) and flood["id"] == alerts_store.alert_id("nws", "flood")
    quake = body["alerts"][1]
    assert quake["magnitude"] == 5.2 and 45 < quake["distanceKm"] < 55

    incidents = body["incidents"]
    assert [i["type"] for i in incidents] == ["Hazardous Mat- Spill-Leak"]  # medical hidden, old and far left out
    assert incidents[0]["hazard"] == "hazmat" and incidents[0]["distanceKm"] < 1
    assert set(incidents[0]) == {"id", "type", "hazard", "time", "distanceKm"}


def test_point_query_is_post_only(client):
    assert client.get("/api/alerts/active", params={"lat": LAT, "lng": LNG}).status_code == 405


def test_no_alerts_elsewhere(client):
    body = client.post("/api/alerts/active", json={"lat": LAT + 3, "lng": LNG}).json()
    assert body["alerts"] == [] and body["survival"] is False and body["topHazard"] is None


def test_survival_off_for_moderate_only(client):
    # Inside the wind advisory and the winter zone but outside the flood polygon and quake radius.
    body = client.post("/api/alerts/active", json={"lat": LAT + 0.28, "lng": LNG - 0.28}).json()
    assert {a["event"] for a in body["alerts"]} == {"Wind Advisory", "Winter Storm Warning"}
    assert body["survival"] is False


def test_alerts_layer(client):
    r = client.get("/api/alerts", params={"bbox": f"{LNG - 1},{LAT - 1},{LNG + 2},{LAT + 1}"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/geo+json"
    assert r.headers["cache-control"] == "public, max-age=60"
    body = r.json()
    assert body["type"] == "FeatureCollection"
    props = {f["properties"]["event"]: f for f in body["features"]}
    assert {"Flash Flood Warning", "Wind Advisory", "Winter Storm Warning", "Earthquake"} <= set(props)
    assert "Old Warning" not in props and "Exercise Warning" not in props
    assert props["Flash Flood Warning"]["geometry"]["type"] == "MultiPolygon"
    quake_types = {f["geometry"]["type"] for f in body["features"] if f["properties"]["hazard"] == "earthquake"}
    assert quake_types == {"Point"}
    assert set(props["Wind Advisory"]["properties"]) == {"id", "event", "hazard", "severity", "headline", "expires"}
    # The far quake (radius ~3 km, 1 degree east) only shows when the box reaches it.
    near = client.get("/api/alerts", params={"bbox": f"{LNG - 1},{LAT - 1},{LNG + 0.5},{LAT + 1}"}).json()
    assert sum(f["properties"]["hazard"] == "earthquake" for f in near["features"]) == 1


@pytest.mark.parametrize("bbox", ["1,2,3", "10,0,5,1", "a,b,c,d", "-200,0,0,1"])
def test_alerts_layer_bad_bbox(client, bbox):
    assert client.get("/api/alerts", params={"bbox": bbox}).status_code == 422


@pytest.mark.parametrize("body", [{"lat": 91, "lng": 0}, {"lat": 0}, {"lat": "x", "lng": 0}, {}])
def test_active_bad_parameters(client, body):
    assert client.post("/api/alerts/active", json=body).status_code == 422


def test_status(client):
    body = client.get("/api/alerts/status").json()
    assert [s["source"] for s in body["sources"]] == ["nws", "usgs", "ipaws", "seattle_fire", "spd_calls"]
    nws, usgs, ipaws, fire, police = body["sources"]
    assert nws["total"] >= nws["active"] >= 3
    assert set(nws) == {"source", "name", "lastAttemptAt", "lastSuccessAt", "lastError", "lastCount",
                        "newestItemAt", "active", "total"}
    assert nws["lastCount"] == 7 and nws["lastSuccessAt"] and body["updatedAt"] == nws["lastSuccessAt"]
    assert (usgs["active"], usgs["total"]) == (2, 2)
    assert (ipaws["active"], ipaws["total"], ipaws["lastSuccessAt"]) == (0, 0, None)
    assert (fire["active"], fire["total"]) == (3, 4)  # calls in the last 2 hours, stored
    assert (police["active"], police["total"]) == (0, 0)


# ---- snapshot ----------------------------------------------------------

def test_snapshot_round_trip(store, tmp_path):
    path = tmp_path / "backend" / alerts_store.SNAPSHOT_NAME
    store.save_snapshot(path)
    copy = AlertStore()
    assert copy.load_snapshot(path)
    assert copy.counts() == store.counts()
    assert {a["source_id"] for a, _ in copy.active_for_point(LAT, LNG)} == \
        {a["source_id"] for a, _ in store.active_for_point(LAT, LNG)}
    assert copy.alerts[("nws", "zoned")]["geom"].equals(store.alerts[("nws", "zoned")]["geom"])
    assert copy.alerts[("usgs", "quake-near")]["point"] == (LNG + 0.45, LAT)
    assert copy.updated_at() == store.updated_at()


def test_bad_snapshot_is_ignored(tmp_path):
    path = tmp_path / alerts_store.SNAPSHOT_NAME
    path.write_text("{not json")
    s = AlertStore()
    assert s.load_snapshot(path) is False and s.alerts == {}
    assert AlertStore().load_snapshot(tmp_path / "missing.json") is False


def test_lifespan_offline_loads_snapshot_without_refresher(store, tmp_path, monkeypatch):
    store.save_snapshot(tmp_path / alerts_store.SNAPSHOT_NAME)
    monkeypatch.setenv("CRIMERADAR_BACKEND_DATA", str(tmp_path))
    fresh = AlertStore()
    monkeypatch.setattr(alerts_store, "STORE", fresh)

    def no_task(*a, **k):
        raise AssertionError("the refresher must not start in offline mode")

    monkeypatch.setattr(alerts_store, "run_refresher", no_task)
    with TestClient(app) as c:
        body = c.get("/api/alerts/status").json()
    assert body["sources"][0]["lastCount"] == 7
    assert fresh.snapshot == tmp_path / alerts_store.SNAPSHOT_NAME and fresh.counts() == store.counts()


def test_http_client_refuses_offline():
    with pytest.raises(RuntimeError, match="OFFLINE"):
        src.http_client()


# ---- refresher with mocked HTTP -------------------------------------------

ZONE_SHAPE = {"type": "Feature", "properties": {"id": "WAZ567", "name": "Cascades", "state": "WA"},
              "geometry": square(-121.5, 47.5, 0.3)}


def feed_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url.startswith(src.NWS_ALERTS_URL):
        assert request.url.params["area"] == "WA" and "User-Agent" in request.headers
        return httpx.Response(200, json=load("nws_alerts.json"))
    if url.endswith("/zones/forecast/WAZ567"):
        return httpx.Response(200, json=ZONE_SHAPE)
    if "/zones/" in url:
        return httpx.Response(404, json={"title": "Not Found"})
    if url.startswith(src.USGS_FEED_URL):
        return httpx.Response(200, json=load("usgs_quakes.json"))
    if url.startswith(src.IPAWS_URL):
        return httpx.Response(200, json=load("ipaws_alerts.json"))
    if url.startswith(src.SEATTLE_FIRE_URL):
        return httpx.Response(200, json=load("seattle_fire.json"))
    if url.startswith(src.SPD_CALLS_URL):
        return httpx.Response(200, json=load("spd_calls.json"))
    raise AssertionError(f"unexpected request {url}")


def mock_client(handler=feed_handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), headers={"User-Agent": "test"})


async def _refresh(store: AlertStore, name: str) -> dict:
    async with mock_client() as client:
        return await store.refresh_feed(client, name)


def test_refresh_nws_fills_zone_shapes_and_saves_snapshot(tmp_path):
    s = AlertStore(snapshot=tmp_path / alerts_store.SNAPSHOT_NAME)
    summary = asyncio.run(_refresh(s, "nws"))
    assert summary["alerts"] == 5 and summary["zones_fetched"] >= 2 and summary["zone_filled"] == 1
    wsw = next(a for a in s.alerts.values() if a["event"] == "Winter Storm Warning")
    assert wsw["geom_source"] == "zones" and wsw["geom"].covers(alerts_store.Point(-121.5, 47.5))
    status = s.feed_status()["nws"]
    assert status["last_count"] == 5 and status["last_error"] is None and status["last_success_at"]
    assert json.loads((tmp_path / alerts_store.SNAPSHOT_NAME).read_text())["status"]["nws"]["last_count"] == 5
    # Second run: zone shapes come from the cache (the 404 ones are retried only after a day).
    assert asyncio.run(_refresh(s, "nws"))["zones_fetched"] == 0


@pytest.mark.parametrize("name,count", [("usgs", 3), ("ipaws", 2), ("seattle_fire", 6), ("spd_calls", 2)])
def test_refresh_other_feeds(name, count):
    s = AlertStore()
    asyncio.run(_refresh(s, name))
    status = s.feed_status()[name]
    assert status["last_count"] == count and status["last_success_at"] and status["newest_item_at"]


def test_refresh_failure_is_recorded_and_backs_off():
    s = AlertStore()

    async def run():
        async with mock_client(lambda r: httpx.Response(503)) as client:
            return await s.refresh_safely(client, "usgs")

    assert asyncio.run(run()) is False
    status = s.feed_status()["usgs"]
    assert "503" in status["last_error"] and status["last_success_at"] is None and status["last_attempt_at"]
    feed = Feed("usgs", 60)
    feed.done(False)
    feed.done(False)
    assert feed.failures == 2
    for _ in range(10):
        feed.done(False)
    assert feed.next_run - alerts_store.time.monotonic() <= alerts_store.MAX_BACKOFF


def test_run_refresher_fetches_every_feed_until_cancelled():
    s = AlertStore()

    async def run():
        task = asyncio.create_task(alerts_store.run_refresher(s, client=mock_client(), tick=0.01))
        for _ in range(500):
            await asyncio.sleep(0.01)
            if len(s.feed_status()) == 5:
                break
        await alerts_store.stop(task)
        return task

    task = asyncio.run(run())
    assert task.cancelled()
    assert set(s.feed_status()) == {"nws", "usgs", "ipaws", "seattle_fire", "spd_calls"}
    assert all(st["last_error"] is None for st in s.feed_status().values())
