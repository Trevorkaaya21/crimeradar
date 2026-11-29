"""Hazard outlook: what may be coming (next ~72 h), where is worst and safest, and where to go.

Data: the in-memory outlook (app/outlook_store.py, refreshed in the background from free sources:
NASA EONET, GDACS, NOAA tsunami.gov, NWS, NWPS, SPC, WPC, Open-Meteo, USGS), the per-cell exposure
grid built by backend/scripts/build_outlook_grid.py (app/hazard_exposure.py) and the safe places
and hazard zones of app.geodata.

Exposure scores are relative (worst to safest within the map), not probabilities. Earthquakes
cannot be predicted: for earthquakes the outlook shows only preparedness (liquefaction and landslide
zones) and the aftershock notice after a large nearby quake.

Privacy: point queries (/outlook, /safe-areas) are POSTs with the location in the body, so
coordinates never appear in a URL or the access log, and their responses are `Cache-Control:
no-store`. The location is used for one query and never stored.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Annotated

import shapely
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from shapely.geometry import mapping

from .. import geodata, outlook_store
from ..alerts_store import to_multipolygon
from .. import hazard_exposure as hx
from ..hazard_taxonomy import HAZARDS
from ..outlook_feeds import SOURCES as OUTLOOK_SOURCES
from ..scoring.riskmodel import GRID
from .safe_places import parse_bbox

router = APIRouter(tags=["hazard outlook"])

MAX_SAFE = 10
AREA_SPACING_M = 400      # suggested areas are at least this far apart
PLACE_CANDIDATES = 200    # suitable places considered before the low-exposure filter
AREA_SIMPLIFY_DEG = 0.0002  # ~20 m: outlook areas for the map
CACHE = {"Cache-Control": "public, max-age=300"}
NO_STORE = {"Cache-Control": "no-store"}
GEODATA_CATEGORIES = ("zones", "terrain")

DISCLAIMER = ("CrimeRadar's hazard outlook combines official forecasts, warnings and NASA observations with simple, "
              "published rules. It is not an official warning. Always follow instructions from local officials and "
              "emergency alerts. Exposure scores compare areas with each other; they are not probabilities. "
              "Earthquakes cannot be predicted.")
SAFE_AREAS_NOTE = ("Distances are straight-line, not routes. Areas come from mapped hazard zones and terrain; "
                   "follow official evacuation routes and signs when they exist.")
ADVICE = {
    "tsunami": "If you feel a strong earthquake near the coast or get a tsunami warning, go on foot to high ground "
               "or inland right away. Do not wait for an official order; stay there until officials give the all clear.",
    "flood": "Move to higher ground before water rises. Never walk or drive through flood water. "
             "In heavy rain stay away from the top and bottom of steep slopes.",
    "earthquake": "Drop, cover and hold on during shaking. Afterwards go to open ground away from buildings, "
                  "power lines and steep slopes; liquefaction zones can lose their footing.",
    "volcano": "For lahars, get out of river valleys that drain the volcano and climb to high ground. "
               "For ash fall, stay indoors with windows closed.",
}


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lng: float = Field(ge=-180, le=180, allow_inf_nan=False)


class SafeAreasQuery(Location):
    hazard: str = Field(description="hazard key from /api/hazards")
    limit: int = Field(3, ge=1, le=MAX_SAFE)


def iso(dt: datetime | None) -> str | None:
    """UTC ISO 8601 with a Z suffix."""
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if dt else None


def label(hazard: str) -> str:
    return HAZARDS.get(hazard, {"label": hazard})["label"]


def check_hazard(hazard: str | None, scored_only: bool = False) -> str:
    try:
        key = geodata.check_hazard(hazard)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if key is None:
        raise HTTPException(422, "hazard is required")
    if scored_only and key not in hx.SCORED_HAZARDS:
        raise HTTPException(422, f"no exposure grid for '{key}'; available: {', '.join(hx.SCORED_HAZARDS)}")
    return key


def outlook_attribution(items: list[dict]) -> str:
    keys = dict.fromkeys(it["source"] for it in items)
    return "; ".join(dict.fromkeys(OUTLOOK_SOURCES[k]["attribution"] for k in keys if k in OUTLOOK_SOURCES))


def exposure_metadata() -> dict:
    """Attribution and sources behind the exposure grid (zones, terrain, safe places)."""
    srcs = geodata.sources(GEODATA_CATEGORIES + ("places",))
    return {"attribution": geodata.attribution(GEODATA_CATEGORIES + ("places",)),
            "sources": [{k: s.get(k) for k in ("key", "name", "license", "attribution", "url", "fetchedAt")}
                        for s in srcs]}


def require_exposure() -> None:
    if not hx.available():
        raise HTTPException(503, "the exposure grid is not built yet; run backend/scripts/build_outlook_grid.py")


# ---- what may be coming ---------------------------------------------------------------------

def item_json(it: dict, dist_m: float) -> dict:
    return {
        "id": it["id"], "hazard": it["hazard"], "hazardLabel": label(it["hazard"]), "level": it["level"],
        "title": it["title"], "summary": it["summary"], "validFrom": iso(it["valid_from"]),
        "validTo": iso(it["valid_to"]), "confidence": it["confidence"],
        "sources": [{"name": s.get("name"), "url": s.get("url"), "observed": s.get("observed")}
                    for s in it.get("sources") or []],
        "distanceKm": round(dist_m / 1000, 1),
    }


@router.post("/outlook")
def outlook(body: Location) -> JSONResponse:
    """Outlook items (next ~72 h) whose area covers or is within 25 km of the point, most serious first,
    plus the point's relative exposure per scored hazard."""
    store = outlook_store.STORE
    near = store.near_point(body.lat, body.lng)
    cell = hx.cell_for(body.lat, body.lng)
    exposure = [{**e, "hazardLabel": label(e["hazard"])} for e in hx.at_cell(cell)]
    return JSONResponse({
        "location": {"lat": round(body.lat, 5), "lng": round(body.lng, 5), "cellId": cell, "inRegion": cell is not None,
                     "exposure": [{k: e[k] for k in ("hazard", "hazardLabel", "score", "level")} for e in exposure]},
        "outlook": [item_json(it, d) for it, d in near],
        "updatedAt": iso(store.updated_at()),
        "attribution": outlook_attribution([it for it, _ in near]),
        "disclaimer": DISCLAIMER,
    }, headers=NO_STORE)


@router.get("/outlook/areas")
def outlook_areas(
    bbox: Annotated[str | None, Query(description="west,south,east,north; default everything")] = None,
) -> JSONResponse:
    """Current outlook areas as GeoJSON MultiPolygons, most serious last (drawn on top)."""
    box = parse_bbox(bbox) if bbox else (-180, -90, 180, 90)
    items = outlook_store.STORE.in_bbox(box)
    features = []
    for it in items:
        geom = shapely.simplify(it["area"], AREA_SIMPLIFY_DEG, preserve_topology=True)
        geom = to_multipolygon(mapping(outlook_store.round_coords(geom))) or it["area"]
        features.append({"type": "Feature", "id": it["id"], "geometry": mapping(geom), "properties": {
            "id": it["id"], "hazard": it["hazard"], "hazardLabel": label(it["hazard"]), "level": it["level"],
            "title": it["title"], "summary": it["summary"], "validFrom": iso(it["valid_from"]),
            "validTo": iso(it["valid_to"]), "confidence": it["confidence"]}})
    return JSONResponse({"type": "FeatureCollection", "features": features,
                         "updatedAt": iso(outlook_store.STORE.updated_at()),
                         "attribution": outlook_attribution(items), "disclaimer": DISCLAIMER},
                        headers={"Cache-Control": "public, max-age=120"})


@router.get("/outlook/sources")
def outlook_sources() -> JSONResponse:
    """Every hazard data source: last fetch, status, licence and attribution. Outlook sources come
    from the running refresher; zone and terrain sources from the last build."""
    status = outlook_store.STORE.source_status()
    counts = outlook_store.STORE.counts()
    rows = []
    for s in geodata.sources(GEODATA_CATEGORIES):
        ok = s.get("status") == "ok"
        rows.append({"key": s["key"], "name": s.get("name"), "category": s.get("category"), "url": s.get("url"),
                     "license": s.get("license"), "attribution": s.get("attribution"),
                     "lastFetch": s.get("fetchedAt"), "lastSuccess": s.get("fetchedAt") if ok else None,
                     "status": s.get("status") or "never", "message": None, "itemCount": s.get("count")})
    for key, meta in OUTLOOK_SOURCES.items():
        st = status.get(key, {})
        rows.append({"key": key, "name": meta["name"], "category": "outlook", "url": meta["url"],
                     "license": meta["license"], "attribution": meta["attribution"],
                     "lastFetch": iso(st.get("last_fetch")), "lastSuccess": iso(st.get("last_success")),
                     "status": st.get("status") or "never", "message": st.get("message"),
                     "itemCount": st.get("item_count"), "active": counts.get(key, 0)})
    rows.sort(key=lambda r: (r["category"] or "", r["key"]))
    return JSONResponse({"sources": rows, "updatedAt": iso(outlook_store.STORE.updated_at()),
                         "exposureGrid": hx.available()}, headers={"Cache-Control": "public, max-age=60"})


# ---- where is worst / safest ----------------------------------------------------------------

@router.get("/hazard-grid")
def hazard_grid(
    hazard: Annotated[str, Query(description="tsunami, flood, earthquake or volcano")],
    bbox: Annotated[str | None, Query(description="west,south,east,north; default the whole grid")] = None,
    level: Annotated[str | None, Query(description="comma-separated: high, moderate, low")] = None,
    factors: Annotated[bool, Query(description="include the factors behind each score")] = True,
) -> Response:
    """Relative exposure (0-100) of every scored land cell as GeoJSON cell polygons, worst to safest."""
    hazard = check_hazard(hazard, scored_only=True)
    levels = None
    if level:
        levels = {v.strip().lower() for v in level.split(",") if v.strip()}
        if not levels <= {"high", "moderate", "low"}:
            raise HTTPException(422, "level must be high, moderate and/or low")
    box = parse_bbox(bbox) if bbox else None
    require_exposure()
    hc = hx.cells(hazard)
    order = sorted(range(len(hc)), key=lambda i: (-int(hc.score[i]), int(hc.cell_id[i]))) if hc else []
    features = []
    counts = {"high": 0, "moderate": 0, "low": 0}
    for i in order:
        if levels and hc.level[i] not in levels:
            continue
        if box and not (box[0] <= hc.lng[i] <= box[2] and box[1] <= hc.lat[i] <= box[3]):
            continue
        counts[hc.level[i]] += 1
        cell = int(hc.cell_id[i])
        props = {"cellId": cell, "score": int(hc.score[i]), "level": hc.level[i]}
        if factors:
            props["factors"] = hc.factors_at(i)
        features.append({"type": "Feature", "id": cell,
                         "geometry": {"type": "Polygon", "coordinates": [GRID.ring(cell)]}, "properties": props})
    body = {"type": "FeatureCollection", "hazard": hazard, "hazardLabel": label(hazard), "levels": hx.LEVELS,
            "counts": counts, "note": "Relative exposure compared with other cells, not a probability.",
            "features": features, **exposure_metadata()}
    return Response(json.dumps(body, separators=(",", ":")), media_type="application/json", headers=CACHE)


# ---- where to go ----------------------------------------------------------------------------

def area_reason(hazard: str, factors: dict, score: int) -> str:
    elev = factors.get("elevationM")
    slope = factors.get("slopeDeg")
    high = f", ground about {round(elev)} m above sea level" if elev is not None else ""
    if hazard == "tsunami":
        return f"High ground outside the mapped tsunami inundation zones{high}"
    if hazard == "flood":
        return (f"Outside mapped flood and landslide zones{high}"
                + (f", gentle slope ({round(slope)}°)" if slope is not None else ""))
    if hazard == "earthquake":
        return ("No mapped liquefaction or landslide zones, not steep"
                + (f" ({round(slope)}°)" if slope is not None else "")
                + "; open ground away from buildings is safest during shaking")
    if hazard == "volcano":
        return f"Outside mapped lahar and lahar-sediment zones{high}"
    return f"Low exposure (score {score})"


@router.post("/safe-areas")
def safe_areas(body: SafeAreasQuery) -> JSONResponse:
    """Where to go: the nearest low-exposure areas for the hazard and the best suitable safe places that
    lie in low-exposure areas (for a tsunami: high ground outside the inundation zones). Hazards without
    an exposure grid (heat, smoke, storms ...) get the nearest suitable places only.

    Places are ranked as /safe-places/nearest ranks them: within 2 km the better-suited kind wins, then
    distance; further places follow by distance."""
    hazard = check_hazard(body.hazard)
    if not geodata.available()["places"]:
        raise HTTPException(503, "safe places are not built yet; run backend/scripts/build_safe_places.py")
    hc = hx.cells(hazard) if hazard in hx.SCORED_HAZARDS else None
    scored = hc is not None
    cell = hx.cell_for(body.lat, body.lng)
    here = hc.index(cell) if scored else None

    areas = []
    for i, dist in (hx.safe_cells_near(hazard, body.lat, body.lng, body.limit, AREA_SPACING_M) if scored else []):
        f = hc.factors_at(i)
        areas.append({"cellId": int(hc.cell_id[i]), "lat": round(float(hc.lat[i]), 6), "lng": round(float(hc.lng[i]), 6),
                      "distanceM": round(dist), "score": int(hc.score[i]), "level": hc.level[i],
                      "reason": area_reason(hazard, f, int(hc.score[i]))})

    candidates = geodata.nearest_for_hazard(body.lat, body.lng, hazard, limit=PLACE_CANDIDATES)
    places = []
    for p in candidates:
        score = level = reason = None
        if scored:
            j = hc.index(hx.cell_for(p.lat, p.lng))
            if j is None or not hc.safe[j]:
                continue
            score, level = int(hc.score[j]), hc.level[j]
            reason = f"{p.kind_label} in a low-exposure area: {area_reason(hazard, hc.factors_at(j), score).lower()}"
        else:
            reason = f"{p.kind_label}, a suitable place for {label(hazard).lower()}"
        places.append({**p.as_json(), "score": score, "level": level, "reason": reason})
        if len(places) >= body.limit:
            break

    meta = exposure_metadata()
    return JSONResponse({
        "hazard": hazard,
        "hazardLabel": label(hazard),
        "location": {"cellId": cell, "inRegion": cell is not None,
                     "score": int(hc.score[here]) if here is not None else None,
                     "level": hc.level[here] if here is not None else None},
        "advice": ADVICE.get(hazard),
        "areas": areas,
        "places": places,
        "note": SAFE_AREAS_NOTE if scored else
        "No exposure map for this hazard yet; these are the nearest suitable places. " + SAFE_AREAS_NOTE,
        "attribution": meta["attribution"],
        "sources": meta["sources"],
        "disclaimer": DISCLAIMER,
    }, headers=NO_STORE)

