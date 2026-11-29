"""Safe places for survival mode: hazards with their suitable kinds of place, places on the map, and the
nearest suitable places for a hazard.

Data comes from backend/scripts/build_safe_places.py through app.geodata (OpenStreetMap and City of
Seattle lists). OSM data is (c) OpenStreetMap contributors, ODbL: every response carries the
attribution, and the app must show it wherever these places are shown.

Privacy: the nearest query is a POST with the location in the body, so coordinates never appear in a
URL or the access log, and its response is `Cache-Control: no-store`.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import geodata

router = APIRouter(tags=["safe places"])

MAX_NEAREST = 20
CACHE = {"Cache-Control": "public, max-age=300"}
NO_STORE = {"Cache-Control": "no-store"}
CATEGORIES = ("places",)


def parse_bbox(value: str) -> tuple[float, float, float, float]:
    """'west,south,east,north' -> floats; 422 when malformed or out of range."""
    try:
        west, south, east, north = (float(v) for v in value.split(","))
    except ValueError:
        raise HTTPException(422, "bbox must be west,south,east,north in degrees") from None
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise HTTPException(422, "bbox must be west,south,east,north with west < east and south < north")
    return west, south, east, north


def parse_kinds(value: str | list[str] | None) -> list[str] | None:
    parts = value.split(",") if isinstance(value, str) else value
    try:
        return geodata.check_kinds([p for p in parts if p.strip()] if parts else None)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def require_places() -> None:
    if not geodata.available()["places"]:
        raise HTTPException(503, "safe places are not built yet; run backend/scripts/build_safe_places.py")


def metadata() -> dict:
    return {"attribution": geodata.attribution(CATEGORIES),
            "sources": [{k: s.get(k) for k in ("key", "name", "license", "attribution", "url", "fetchedAt")}
                        for s in geodata.sources(CATEGORIES)]}


@router.get("/hazards")
def hazards(response: Response) -> dict:
    """Every hazard key with its label and the kinds of safe place to go to, best first."""
    response.headers.update(CACHE)
    return {"hazards": [{"key": key, "label": label, "placeKinds": list(geodata.HAZARD_PLACE_KINDS[key])}
                        for key, label in geodata.HAZARDS.items()]}


@router.get("/safe-places")
def safe_places(
    bbox: Annotated[str, Query(description="west,south,east,north in degrees")],
    kinds: Annotated[str | None, Query(description="comma-separated place kinds; default all but social_shelter")] = None,
) -> JSONResponse:
    """Safe places inside the box as GeoJSON points (at most 2000, closest to the box center first;
    `truncated` is true when there were more). OSM places within 150 m of an official place of the same
    kind are left out."""
    box = parse_bbox(bbox)
    wanted = parse_kinds(kinds)
    require_places()
    places, truncated = geodata.places_in_bbox(box, wanted)
    features = []
    for p in places:
        props = p.as_json()
        lat, lng = props.pop("lat"), props.pop("lng")
        features.append({"type": "Feature", "id": p.place_id,
                         "geometry": {"type": "Point", "coordinates": [lng, lat]}, "properties": props})
    return JSONResponse({"type": "FeatureCollection", "truncated": truncated, "features": features, **metadata()},
                        headers=CACHE)


class NearestQuery(BaseModel):
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lng: float = Field(ge=-180, le=180, allow_inf_nan=False)
    hazard: str | None = Field(None, description="hazard key from /api/hazards; default every kind counts")
    kinds: list[str] | None = Field(None, description="only these place kinds (narrows the hazard's kinds)")
    limit: int = Field(5, ge=1, le=MAX_NEAREST)


@router.post("/safe-places/nearest")
def nearest(body: NearestQuery) -> JSONResponse:
    """The nearest suitable safe places for a hazard.

    Within 2 km, places are ordered by how suitable their kind is for the hazard, then by straight-line
    distance. When fewer than `limit` suitable places are that close, the nearest ones further away
    follow, by distance. Without a hazard, every kind counts and only distance matters.
    """
    try:
        hazard = geodata.check_hazard(body.hazard)
        wanted = parse_kinds(body.kinds)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    require_places()
    places = geodata.nearest_for_hazard(body.lat, body.lng, hazard, wanted, body.limit)
    return JSONResponse({"hazard": hazard, "places": [p.as_json() for p in places], **metadata()},
                        headers=NO_STORE)
