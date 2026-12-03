"""Route scoring API: route options with trade-offs, the departure-time slider, the risk heatmap.

Locations travel in POST bodies, never in URLs, so they never reach access logs. Nothing about a
trip is stored.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field

from .. import live
from ..scoring import clock
from ..scoring.riskmodel import DAY_TYPES, GRID, DataNotReady, RiskModel, get_model
from ..scoring.routing import Route, RoutingError, get_router
from ..scoring.parking import ParkingError, find_parking
from ..scoring.service import TripError, plan_trip, timeline

router = APIRouter(tags=["routes"])
NO_STORE = {"Cache-Control": "no-store"}


class LatLng(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class TripRequest(BaseModel):
    origin: LatLng = Field(alias="from")
    destination: LatLng = Field(alias="to")
    mode: Literal["walk", "bike"] = "walk"
    lens: Literal["walk", "park", "home"] = "walk"
    leaveAt: str | None = Field(None, description="ISO date-time in Seattle time, or 'now' (default)")
    preference: Literal["fastest", "balanced", "safer"] = "balanced"
    saferDetour: bool = Field(True, description="Also ask for a route that avoids the riskiest blocks")

    model_config = {"populate_by_name": True}


class TimelineRequest(TripRequest):
    hours: int = Field(6, ge=1, le=24)
    stepMinutes: Literal[15, 30, 60] = 30


def model_or_503() -> RiskModel:
    try:
        return get_model()
    except DataNotReady as exc:
        raise HTTPException(503, str(exc)) from None


def departure_or_422(value: str | None):
    try:
        return clock.parse_departure(value)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/routes")
def routes(req: TripRequest, response: Response) -> dict:
    """Up to 3 routes scored for the time you travel, the recommended one first, each with its reason."""
    response.headers.update(NO_STORE)
    model = model_or_503()
    depart = departure_or_422(req.leaveAt)
    # Crimes of the last hours (user reports, 911 "scenes of violence") matter only for a trip that starts now:
    # the routes are asked to go around them, and the recommendation moves off any route that passes one.
    now_trip = req.leaveAt in (None, "", "now")
    crimes = live.route_crimes() if now_trip else []
    try:
        plan = plan_trip(get_router(), model, (req.origin.lat, req.origin.lng),
                         (req.destination.lat, req.destination.lng), req.mode, req.lens, depart,
                         req.preference, req.saferDetour, [(c["lat"], c["lng"]) for c in crimes])
    except TripError as exc:
        raise HTTPException(422, str(exc)) from None
    except RoutingError as exc:
        raise HTTPException(502, str(exc)) from None
    if now_trip:
        live.apply_to_plan(plan, crimes=crimes)
    else:
        plan["liveNote"] = None
        for r in plan["routes"]:
            r["live"] = []
    return plan


@router.post("/routes/timeline")
def routes_timeline(req: TimelineRequest, response: Response) -> dict:
    """How each route's crime exposure changes if you leave later (for the "leave at" slider).
    Scores exactly the routes `/routes` returns for the same body, with the same ids (R1-R3) and order."""
    response.headers.update(NO_STORE)
    model = model_or_503()
    depart = departure_or_422(req.leaveAt)
    try:
        plan = plan_trip(get_router(), model, (req.origin.lat, req.origin.lng),
                         (req.destination.lat, req.destination.lng), req.mode, req.lens, depart,
                         req.preference, req.saferDetour)
    except TripError as exc:
        raise HTTPException(422, str(exc)) from None
    except RoutingError as exc:
        raise HTTPException(502, str(exc)) from None
    out = []
    for i, r in enumerate(plan["routes"]):
        route = Route([(lat, lng) for lng, lat in r["geometry"]["coordinates"]], r["durationS"], r["distanceKm"] * 1000)
        out.append({"id": r["id"], "index": i, "role": r["role"], "minutes": r["minutes"],
                    "points": timeline(model, route, depart, req.lens, req.mode, req.hours, req.stepMinutes)})
    return {"lens": req.lens, "recommendedId": plan["recommendedId"], "routes": out}


@router.get("/risk/meta")
def risk_meta(response: Response) -> dict:
    """Lenses, level thresholds, data window and how much the city redacts, for labels in the app."""
    response.headers["Cache-Control"] = "public, max-age=3600"
    return model_or_503().meta()


@router.get("/risk/heatmap")
def heatmap(response: Response,
            lens: Literal["walk", "park", "home"] = "walk",
            dayType: Literal["weekday", "weekend"] = "weekday",
            hour: int = Query(20, ge=0, le=23),
            minLevel: Literal["low", "elevated", "high"] = "low") -> dict:
    """Block-level risk for one lens at one hour, as GeoJSON polygons (the time slider's map layer)."""
    response.headers["Cache-Control"] = "public, max-age=3600"
    model = model_or_503()
    m = model.lens(lens)
    dtype = DAY_TYPES.index(dayType)
    keep = {"low": 0, "elevated": 1, "high": 2}[minLevel]
    features = []
    values = m.intensity[:, dtype, hour]
    for cell in (values > 0).nonzero()[0]:
        v = float(values[cell])
        level = model.level(lens, v)
        if {"low": 0, "elevated": 1, "high": 2}[level] < keep:
            continue
        features.append({"type": "Feature",
                         "geometry": {"type": "Polygon", "coordinates": [GRID.ring(int(cell))]},
                         "properties": {"cell": int(cell), "intensity": round(v, 3), "level": level,
                                        "score": model.score(lens, v)}})
    return {"type": "FeatureCollection", "lens": lens, "dayType": dayType, "hour": hour, "features": features}




class ParkingRequest(BaseModel):
    near: LatLng
    arriveAt: str | None = Field(None, description="ISO date-time in Seattle time, or 'now' (default)")
    stayMinutes: int = Field(120, ge=15, le=24 * 60)
    radiusM: int = Field(600, ge=100, le=2000)
    limit: int = Field(3, ge=1, le=10)


@router.post("/parking")
def parking(req: ParkingRequest, response: Response) -> dict:
    """Parking near a destination ranked by car break-ins during your stay and the walk to the door."""
    response.headers.update(NO_STORE)
    model = model_or_503()
    arrive = departure_or_422(req.arriveAt)
    try:
        return find_parking(model, (req.near.lat, req.near.lng), arrive, req.stayMinutes, req.radiusM, req.limit)
    except ParkingError as exc:
        raise HTTPException(422, str(exc)) from None
