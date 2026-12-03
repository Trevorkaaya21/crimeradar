"""Official alerts for a location, an alerts map layer and feed freshness.

Served from the in-memory store (alerts_store.py), which the background refresher fills.
The caller's coordinates are used for one query and never stored or logged: the point query is a
POST with a JSON body, so the coordinates never appear in a URL or the access log.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Annotated

import numpy as np
import shapely
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field
from shapely.geometry import MultiPolygon, mapping

from .. import alerts_store
from ..alerts_rules import hide_call, incident_hazard, is_survival, severity_rank
from ..hazard_taxonomy import HAZARDS

router = APIRouter(tags=["alerts"])

FEEDS = {
    "nws": "National Weather Service alerts",
    "usgs": "USGS earthquakes (M2.5+, past day)",
    "ipaws": "FEMA IPAWS alert archive (OpenFEMA, delayed)",
    "seattle_fire": "Seattle Fire real-time 911 dispatches",
    "spd_calls": "Seattle Police 911 calls (published a few days late)",
}
SIMPLIFY_DEG = 0.001
DECIMALS = 5


class Location(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)


# ---- helpers ---------------------------------------------------

def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def sort_alerts(alerts: list[dict]) -> list[dict]:
    """Most severe first, then by onset (earliest first; missing onset last)."""
    latest = datetime.max.replace(tzinfo=timezone.utc)
    return sorted(alerts, key=lambda a: (-severity_rank(a["severity"]), a["_onset"] or latest))


def parse_bbox(value: str) -> tuple[float, float, float, float]:
    try:
        west, south, east, north = (float(v) for v in value.split(","))
    except ValueError:
        raise HTTPException(422, "bbox must be west,south,east,north in degrees")
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise HTTPException(422, "bbox must be west,south,east,north with west < east and south < north")
    return west, south, east, north


def _round(geom):
    return shapely.transform(geom, lambda c: np.round(c, DECIMALS))


def feature_geometry(alert: dict) -> dict:
    """Simplified polygons, or the epicenter point for earthquakes."""
    if alert["geom"] is not None:
        geom = shapely.simplify(alert["geom"], SIMPLIFY_DEG, preserve_topology=True)
        if not isinstance(geom, MultiPolygon):
            geom = MultiPolygon([geom])
        return mapping(_round(geom))
    lng, lat = alert["point"]
    return {"type": "Point", "coordinates": [round(lng, DECIMALS), round(lat, DECIMALS)]}


# ---- endpoints -------------------------------------------------

@router.post("/alerts/active")
def active_alerts(body: Location, response: Response) -> dict:
    """Alerts that cover the point, nearby Seattle Fire incidents, and whether survival mode applies."""
    response.headers["Cache-Control"] = "no-store"
    store = alerts_store.STORE
    alerts = []
    survival = False
    for a, distance_km in store.active_for_point(body.lat, body.lng):
        survival = survival or is_survival(a)
        alerts.append({
            "id": a["id"], "source": a["source"], "event": a["event"], "hazard": a["hazard"],
            "hazardLabel": HAZARDS.get(a["hazard"], HAZARDS["other"])["label"],
            "severity": a["severity"], "urgency": a["urgency"], "certainty": a["certainty"],
            "headline": a["headline"], "description": a["description"], "instruction": a["instruction"],
            "areaDesc": a["area_desc"], "sender": a["sender"],
            "effective": _iso(a["effective"]), "expires": _iso(a["expires"]), "url": a["url"],
            "magnitude": a["magnitude"], "distanceKm": round(distance_km, 1),
            "_onset": a["onset"] or a["effective"] or a["sent"],
        })
    alerts = sort_alerts(alerts)
    for a in alerts:
        del a["_onset"]

    incidents = [
        {"id": c["source_call_id"], "type": c["call_type"], "hazard": incident_hazard(c["call_type"]),
         "time": _iso(c["call_time"]), "distanceKm": round(distance_km, 2)}
        for c, distance_km in store.incidents_near(body.lat, body.lng)
        if not hide_call(c["call_type"])
    ]
    return {
        "location": {"lat": body.lat, "lng": body.lng},
        "alerts": alerts,
        "incidents": incidents,
        "survival": survival,
        "topHazard": alerts[0]["hazard"] if alerts else None,
        "updatedAt": _iso(store.updated_at()),
    }


@router.get("/alerts")
def alerts_layer(bbox: Annotated[str, Query(description="west,south,east,north")]) -> Response:
    """Active alerts in a bounding box as GeoJSON (polygons, or epicenter points for earthquakes)."""
    west, south, east, north = parse_bbox(bbox)
    features = [{
        "type": "Feature",
        "id": a["id"],
        "geometry": feature_geometry(a),
        "properties": {"id": a["id"], "event": a["event"], "hazard": a["hazard"], "severity": a["severity"],
                       "headline": a["headline"], "expires": _iso(a["expires"])},
    } for a in alerts_store.STORE.active_in_bbox(west, south, east, north)]
    text = json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":"))
    return Response(content=text, media_type="application/geo+json",
                    headers={"Cache-Control": "public, max-age=60"})


@router.get("/alerts/status")
def alerts_status() -> dict:
    """Per-source freshness: last fetch, last error, items in the last fetch, active and stored counts."""
    store = alerts_store.STORE
    status = store.feed_status()
    counts = store.counts()
    sources = []
    for feed, name in FEEDS.items():
        s = status.get(feed, {})
        active, total = counts.get(feed, (0, 0))
        sources.append({
            "source": feed, "name": name,
            "lastAttemptAt": _iso(s.get("last_attempt_at")), "lastSuccessAt": _iso(s.get("last_success_at")),
            "lastError": s.get("last_error"), "lastCount": s.get("last_count"),
            "newestItemAt": _iso(s.get("newest_item_at")),
            "active": active, "total": total,
        })
    return {"sources": sources, "updatedAt": _iso(store.updated_at())}
