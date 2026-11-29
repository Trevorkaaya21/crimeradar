from fastapi.testclient import TestClient

from app import geo, privacy
from app.main import app


def test_health():
    body = TestClient(app).get("/api/health").json()
    assert body["status"] == "ok" and set(body) >= {"crimeData", "backendData"}


def test_redact_removes_coordinates():
    line = 'GET /api/x?lat=47.61&lng=-122.33&kind=shelter HTTP/1.1'
    assert privacy.redact(line) == 'GET /api/x?lat=[redacted]&lng=[redacted]&kind=shelter HTTP/1.1'


def test_geo_helpers():
    d = geo.haversine((47.6097, -122.3422), (47.6205, -122.3493))  # Pike Place to the Space Needle
    assert 1250 < d < 1400
    pts = geo.densify([(47.60, -122.33), (47.61, -122.33)], 25)
    assert abs(sum(step for _, step in pts) - geo.haversine((47.60, -122.33), (47.61, -122.33))) < 0.01
    x, y = geo.SEATTLE_XY.to_xy(47.62, -122.30)
    lat, lng = geo.SEATTLE_XY.to_latlng(x, y)
    assert abs(lat - 47.62) < 1e-9 and abs(lng + 122.30) < 1e-9
