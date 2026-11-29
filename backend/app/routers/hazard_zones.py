"""Official hazard zones for survival mode: tsunami inundation, liquefaction, landslide, flood and lahar
areas, as simplified GeoJSON for the map.

Data comes from backend/scripts/build_hazard_zones.py through app.geodata. Every response lists the
sources and licences of the zones it contains.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from .. import geodata
from .safe_places import CACHE, parse_bbox

router = APIRouter(tags=["hazard zones"])

ZONE_SIMPLIFY_DEG = 0.00005  # ~5 m: outlines for the map


@router.get("/hazard-zones")
def hazard_zones(
    hazard: Annotated[str | None, Query(description="hazard key; default every zone")] = None,
    bbox: Annotated[str | None, Query(description="west,south,east,north")] = None,
    kind: Annotated[str | None, Query(description=", ".join(geodata.ZONE_KINDS))] = None,
) -> JSONResponse:
    """Official hazard-zone polygons whose bounding box overlaps `bbox`, low to high level.
    `hazard=flood` includes landslide areas (heavy rain triggers them); `hazard=earthquake` is
    liquefaction and landslide areas."""
    try:
        hazard = geodata.check_hazard(hazard)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    kind = kind.strip().lower() if kind else None
    if kind is not None and kind not in geodata.ZONE_KINDS:
        raise HTTPException(422, f"unknown zone kind '{kind}'; use {', '.join(geodata.ZONE_KINDS)}")
    box = parse_bbox(bbox) if bbox else (-180, -90, 180, 90)
    if not geodata.available()["zones"]:
        raise HTTPException(503, "hazard zones are not built yet; run backend/scripts/build_hazard_zones.py")
    zones = geodata.zones_in_bbox(box, hazard=hazard, kinds=[kind] if kind else None)
    used = {z.source for z in zones}
    sources = [{k: s.get(k) for k in ("key", "name", "license", "attribution", "url", "fetchedAt")}
               for s in geodata.sources(["zones"]) if s["key"] in used]
    return JSONResponse({
        "type": "FeatureCollection",
        "features": [z.as_feature(ZONE_SIMPLIFY_DEG, hazard) for z in zones],
        "attribution": "; ".join(dict.fromkeys(s["attribution"] for s in sources if s.get("attribution"))),
        "sources": sources,
    }, headers=CACHE)
