"""Disaster simulator ("digital twin" demo mode): POST /api/simulate, GET /api/simulate/presets.

Drop a test calamity on Seattle and a user somewhere near it; CrimeRadar says whether the user is in
danger, what to do, which safe place to go to and how to get there. **Every result is a simulation for
demos, not a real alert.** Nothing is stored: the scenario lives only in the request, and the response
carries `share.hash`, a URL fragment (`#h=...`) the web page puts in its share link. A fragment never
reaches any server, so a shared link replays the scenario without the server keeping anything.

Request: `{hazard, origin: {lat, lng}, event: {lat, lng, size?, params?}, mode: walk|drive}`.
`size` is the magnitude for an earthquake and a radius in meters for everything else (defaults in
`app/simulation/models.py`). `params`: `windDeg` (direction the wind blows FROM, degrees) and `windKmh`
for wildfire, hazmat, storm, air quality and volcano; `scenario` (`cascadia` | `seattle_fault`) for a
tsunami; `depthM` for a flood.

Models (simple and explainable on purpose; each response repeats its own in `scenario.model`):

- **earthquake**: intensity rings from magnitude, severe within 10^(0.5M-2.9) km (M6.8 = 3.2 km),
  moderate within 10^(0.5M-2.0) km (M6.8 = 25 km). Liquefaction-prone areas (hazard zones) inside the
  moderate ring become severe from M6. Destination: an emergency assembly point or hub (open ground)
  outside the severe zone; guidance: drop, cover, hold on, then move to open ground.
- **tsunami**: the WA DNR inundation polygons (hazard zones) for the chosen scenario (water deeper
  than 1 ft = severe, up to 1 ft = moderate), clipped to `size` meters around the event, plus an
  evacuation margin of low ground (grid cells at most 10 m above sea level, AWS Terrain Tiles) within
  about 1.2 km of the inundation. Without the polygons: cells within `size` at most 5 m (severe) or
  10 m (moderate) above sea level. Open-water cells never count as land or high ground. Destination:
  the nearer of high ground (a cell >= 15 m, outside the zones) and a suitable safe place outside the
  zones; a warning when the first wave could arrive first.
- **flood**: water rises `depthM` (default 3 m) above the ground at the event; cells within `size` up
  to half that height above it are severe, up to the full height moderate (plus mapped FEMA and City
  flood zones). Destination: high ground or a hub outside.
- **wildfire**: a wind-driven ellipse; the head moves downwind at 5 + 1.5 x wind km/h meters per
  minute, the back at 15 % of that, length-to-breadth 1 + wind/20. Severe = fire area after 60 min
  (timeline at 0/15/30/60 min); moderate = embers and smoke up to 2.2 x as far. Places downwind of the
  fire are penalised, so the pick is upwind or crosswind.
- **conflict** (air raid / attack): severe target circle of `size` m, moderate 3 x. Destination: the
  nearest bomb shelter, bunker or underground station even inside the moderate zone (going underground
  beats fleeing); other kinds only as a fallback.
- **hazmat**: an isolation circle of `size` m plus a downwind plume (severe 4 x size, moderate 14 x
  size long, scaled by wind). Inside the moderate zone: shelter in place; inside the severe zone: leave
  across the wind, then upwind.
- **storm**: a damage path along the storm track (severe) inside the storm cell (moderate).
- **heat, winter, air quality**: rings (air quality: a smoke plume downwind); destination: the nearest
  cooling, warming or clean-air place (community centres, shelters).
- **volcano**: blast circle plus mapped lahar zones (severe) and a downwind ashfall plume (moderate).
- **crime, other**: severe circle of `size` m, moderate 2.5 x.

Safe places inside the severe zone are never chosen, except for heat, winter and air quality, where the
danger is being outdoors and the public building is the refuge. Places are ranked by straight-line
distance x the hazard's kind rank (`geodata.HAZARD_PLACE_KINDS`), with penalties for the moderate zone,
for being downwind, for low ground, and for lying beyond the severe zone.

Routing (free, no keys; app/simulation/routing.py): OSRM routes and detours from the shared Router,
plus Valhalla with the severe zone as `exclude_polygons` when the user starts outside it and the zone is
small enough; a straight line when neither answers. The candidate with the least length inside the
danger zones wins (score = meters + 25 x severe meters + 4 x moderate meters the user was not already
in). `avoidsDanger`: the route never enters the severe zone (or, starting inside it, leaves it once and
does not come back).

Privacy: coordinates are used for this request only. They are never stored or logged (request bodies
are not logged; the response is `Cache-Control: no-store`). Routing servers receive the two route end
points and the zone outline, nothing else.
"""

from __future__ import annotations

import math
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from shapely.geometry import LineString

from .. import geodata
from ..geo import SEATTLE
from ..hazard_taxonomy import HAZARDS
from ..simulation import geometry as geo
from ..simulation import guidance as gd
from ..simulation import models, routing, terrain
from ..simulation.presets import HAZARD_SPECS, PRESETS, WIND_HAZARDS, share_hash

router = APIRouter(tags=["simulator"])

# The data region: the Seattle box (app.geo.SEATTLE, the crime grid) plus about 10 km.
MARGIN_LAT, MARGIN_LNG = 0.09, 0.13
SIZE_LIMITS = {"earthquake": (3.0, 9.5)}
RADIUS_LIMITS = (50.0, 50_000.0)
UNDERGROUND = {"bomb_shelter", "bunker", "underground_station"}
INDOOR_HAZARDS = {"earthquake", "heat", "winter", "air_quality", "storm"}
# The danger is being outdoors: a public building inside the zone is the refuge itself.
INDOOR_REFUGE = {"heat", "winter", "air_quality"}
OPEN_GROUND = {"assembly_point", "emergency_hub"}
LEAVE_AFTER_MIN = {"earthquake": 2}
MAX_CANDIDATE_PLACES = 150
CANDIDATE_RADIUS_M = 60_000
DISCLAIMER = ("SIMULATION: a demo scenario, not a real alert. In a real emergency, follow official "
              "instructions and Wireless Emergency Alerts.")
NO_STORE = {"Cache-Control": "no-store"}


class LatLng(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class EventParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    windDeg: float | None = Field(default=None, ge=0, le=360)
    windKmh: float | None = Field(default=None, ge=0, le=150)
    scenario: Literal["cascadia", "seattle_fault"] | None = None
    depthM: float | None = Field(default=None, ge=0.5, le=15)


class Event(LatLng):
    size: float | None = None
    params: EventParams | None = None


class SimulateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hazard: str
    origin: LatLng
    event: Event
    mode: Literal["walk", "drive"] = "walk"


def in_region(p: LatLng) -> bool:
    return (SEATTLE["south"] - MARGIN_LAT <= p.lat <= SEATTLE["north"] + MARGIN_LAT
            and SEATTLE["west"] - MARGIN_LNG <= p.lng <= SEATTLE["east"] + MARGIN_LNG)


def validate(req: SimulateRequest) -> tuple[str, float, dict]:
    hazard = req.hazard.strip().lower()
    if hazard not in HAZARDS:
        raise HTTPException(422, f"unknown hazard '{req.hazard}'; use {', '.join(HAZARDS)}")
    for name, point in (("origin", req.origin), ("event", req.event)):
        if not in_region(point):
            raise HTTPException(422, (
                f"The {name} is outside the simulator's data region. The simulator covers Seattle: latitude "
                f"{SEATTLE['south']} to {SEATTLE['north']}, longitude {SEATTLE['west']} to {SEATTLE['east']}, "
                "plus about 10 km around it."))
    size = req.event.size if req.event.size is not None else models.DEFAULT_SIZE[hazard]
    low, high = SIZE_LIMITS.get(hazard, RADIUS_LIMITS)
    if math.isnan(size) or not (low <= size <= high):
        what = "magnitude" if hazard == "earthquake" else "radius in meters"
        raise HTTPException(422, f"event.size ({what}) must be between {low:g} and {high:g} for {hazard}")
    params = req.event.params.model_dump(exclude_none=True) if req.event.params else {}
    return hazard, float(size), params


# ---- zones ----

def finalize(zones: models.Zones):
    """(severe, moderate) unions; the moderate zone excludes the severe one."""
    severe = geo.union(zones.severe)
    moderate = geo.difference(geo.union(zones.moderate), severe)
    return severe, moderate


def zone_cells(sev, mod) -> dict[str, list[int]]:
    severe = models.cells_in(sev)
    taken = set(severe)
    return {"severe": severe, "moderate": [c for c in models.cells_in(mod) if c not in taken]}


def user_status(sev, mod, lat: float, lng: float) -> str:
    return ("inside_severe" if geo.contains(sev, lat, lng) else
            "inside_moderate" if geo.contains(mod, lat, lng) else "outside")


def candidate_places(hazard: str, sev, mod, lat: float, lng: float) -> list[dict]:
    kinds = geodata.HAZARD_PLACE_KINDS[hazard]
    rank = {k: i for i, k in enumerate(kinds, 1)}
    out = []
    for p in geodata.places_near(lat, lng, CANDIDATE_RADIUS_M, kinds=kinds)[:MAX_CANDIDATE_PLACES]:
        out.append({"place": p.as_json(), "rank": rank[p.kind],
                    "inSevere": geo.contains(sev, p.lat, p.lng), "inModerate": geo.contains(mod, p.lat, p.lng),
                    "crossesSevere": sev is not None and LineString([(lng, lat), (p.lng, p.lat)]).intersects(sev)})
    return out


def points_outside(sev, mod, points: list[tuple[float, float]]) -> list[bool]:
    return [not (geo.contains(sev, lat, lng) or geo.contains(mod, lat, lng)) for lat, lng in points]


def severe_rings(sev) -> list[list[tuple[float, float]]]:
    """Outer rings of the simplified severe zone as (lat, lng), for Valhalla's exclude_polygons."""
    if sev is None:
        return []
    simple = geo.polygons(sev.simplify(0.0004, preserve_topology=True))
    if simple is None:
        return []
    polys = list(simple.geoms) if simple.geom_type == "MultiPolygon" else [simple]
    return [[(round(y, 6), round(x, 6)) for x, y in poly.exterior.coords] for poly in polys]


def danger_metrics(sev, mod, lines: list[list[list[float]]]) -> list[tuple[float, float, int]]:
    out = []
    for coords in lines:
        ln = LineString(coords)
        severe_m, parts = geo.length_inside(ln, sev)
        moderate_m, _ = geo.length_inside(ln, mod)
        out.append((severe_m, moderate_m, parts))
    return out


# ---- destination choice ----

COMPASS = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"]


def compass(deg: float) -> str:
    return COMPASS[round(deg / 45) % 8]


def fmt_distance(m: float) -> str:
    return f"{m / 1000:.1f} km" if m >= 1000 else f"{round(m / 10) * 10:.0f} m"


def score_place(c: dict, hazard: str, zones: models.Zones, status: str, event: tuple[float, float],
                elevations: dict[int, float] | None) -> float | None:
    p = c["place"]
    if c["inSevere"] and hazard not in INDOOR_REFUGE:
        return None
    score = max(p["distanceM"], 50) * (1 + 0.5 * (c["rank"] - 1))
    if hazard == "conflict":
        score *= 1 if p["kind"] in UNDERGROUND else 3
    elif hazard == "earthquake":
        score *= 1 if p["kind"] in OPEN_GROUND else 4  # hospitals are for the injured, not a meeting point
    elif c["inModerate"] and hazard not in INDOOR_HAZARDS:
        score *= 4 if hazard in ("tsunami", "flood") else 2.5
    if c["crossesSevere"] and status != "inside_severe":
        score *= 2
    if zones.downwind is not None:
        toward = geo.bearing(event[0], event[1], p["lat"], p["lng"])
        if geo.angle_diff(toward, zones.downwind) < 50:
            score *= 2
    if elevations and zones.high_ground_m is not None:
        cell = terrain.cell_at(p["lat"], p["lng"])
        if cell is not None and elevations.get(cell, 999) < zones.high_ground_m - 5:
            score *= 3
    return score


def place_reason(c: dict, hazard: str, zones: models.Zones, elevations: dict[int, float] | None) -> str:
    p = c["place"]
    where = ("inside the zone, but indoors is the refuge" if c["inSevere"] else
             "outside the danger zone" if not c["inModerate"] else "outside the severe zone")
    base = f"{p['kindLabel']}, {fmt_distance(p['distanceM'])} away, {where}"
    if hazard == "conflict" and p["kind"] in UNDERGROUND:
        return f"{base}. Underground is the safest place in an air raid, so it beats leaving the city."
    if hazard == "earthquake" and p["kind"] in OPEN_GROUND:
        return f"{base}. Open ground away from buildings, where neighbours meet after a quake."
    if elevations and zones.high_ground_m is not None:
        cell = terrain.cell_at(p["lat"], p["lng"])
        if cell is not None and cell in elevations:
            return f"{base}, about {elevations[cell]:.0f} m above sea level."
    if zones.downwind is not None:
        return f"{base}, out of the path of the wind-driven spread."
    if hazard in ("heat", "winter", "air_quality"):
        return f"{base}: a public building to cool down, warm up or breathe cleaner air."
    return f"{base}."


def high_ground(origin: tuple[float, float], zones: models.Zones, cells: dict[str, list[int]],
                elevations: dict[int, float] | None, water: set[int]) -> dict | None:
    if not elevations or zones.high_ground_m is None:
        return None
    affected = set(cells["severe"]) | set(cells["moderate"]) | set(water)
    best = None
    for cell, elev in elevations.items():
        if elev < zones.high_ground_m or cell in affected:
            continue
        lat, lng = terrain.cell_center(cell)
        d = geo.meters(origin[0], origin[1], lat, lng)
        if best is None or d < best[0]:
            best = (d, elev, lat, lng)
    if best is None:
        return None
    d, elev, lat, lng = best
    direction = compass(geo.bearing(origin[0], origin[1], lat, lng))
    return {"type": "area", "area": {"kind": "high_ground", "name": f"High ground {fmt_distance(d)} {direction}",
                                     "lat": round(lat, 6), "lng": round(lng, 6), "elevationM": round(elev),
                                     "distanceM": round(d)},
            "reason": f"Ground about {elev:.0f} m above sea level, outside the flooded area: the nearest high ground."}


def escape_area(origin: tuple[float, float], zones: models.Zones, sev, mod) -> dict | None:
    """Nearest point outside both zones, across the wind first, then upwind."""
    if zones.downwind is None:
        return None
    options = [(zones.downwind + 90, "across the wind"), (zones.downwind - 90, "across the wind"),
               (zones.downwind + 180, "upwind")]
    points, meta = [], []
    for dist in range(300, 6001, 300):
        for b, label in options:
            points.append(geo.move(origin[0], origin[1], b % 360, dist))
            meta.append((dist, b % 360, label))
    for ok, (lat, lng), (dist, b, label) in zip(points_outside(sev, mod, points), points, meta):
        if ok:
            return {"type": "area", "area": {"kind": "open_area", "name": f"Open area {fmt_distance(dist)} {compass(b)}",
                                             "lat": round(lat, 6), "lng": round(lng, 6), "distanceM": dist},
                    "reason": f"The nearest point outside the danger zone, {label} of the spread."}
    return None


def nav_summary(coords: list[list[float]], distance_m: float, duration_s: float) -> dict:
    """'Head southeast · 430 m · 6 min': the first heading of the route, its length and time."""
    start = coords[0]
    target, walked = coords[-1], 0.0
    for a, b in zip(coords, coords[1:]):
        walked += geo.meters(a[1], a[0], b[1], b[0])
        if walked >= 40:
            target = b
            break
    heading = geo.bearing(start[1], start[0], target[1], target[0])
    minutes = max(1, round(duration_s / 60))
    return {"heading": round(heading), "headingLabel": compass(heading),
            "summary": f"Head {compass(heading)} · {fmt_distance(distance_m)} · {minutes} min"}


# ---- endpoints ----

@router.get("/simulate/presets")
def presets(response: Response) -> dict:
    """Demo scenarios and per-hazard input specs for the simulator page (no user data)."""
    response.headers["Cache-Control"] = "public, max-age=3600"
    return {"hazards": HAZARD_SPECS, "presets": PRESETS, "windHazards": sorted(WIND_HAZARDS),
            "disclaimer": DISCLAIMER}


@router.post("/simulate")
def simulate(req: SimulateRequest, response: Response) -> dict:
    """Run a simulated calamity (demo mode). See the module docstring for the models."""
    hazard, size, params = validate(req)
    origin = (req.origin.lat, req.origin.lng)
    event = (req.event.lat, req.event.lng)

    ground = terrain.terrain() if hazard in models.TERRAIN_HAZARDS else None
    elevations, water = ground if ground else (None, set())
    zones = models.build(hazard, event[0], event[1], size, params, ground)
    sev, mod = finalize(zones)
    growth = [(t, gm) for t, gm in zones.growth if gm is not None and not gm.is_empty]
    cells = zone_cells(sev, mod)
    status = user_status(sev, mod, *origin)
    places = candidate_places(hazard, sev, mod, *origin)
    scored = sorted(((s, c) for c in places
                     if (s := score_place(c, hazard, zones, status, event, elevations)) is not None),
                    key=lambda sc: sc[0])
    area = high_ground(origin, zones, cells, elevations, water) if status != "outside" else None
    if area is None and status != "outside" and hazard in ("wildfire", "hazmat", "volcano"):
        area = escape_area(origin, zones, sev, mod)
    rings = severe_rings(sev) if status != "inside_severe" else []

    options = [{"type": "place", "place": c["place"], "reason": place_reason(c, hazard, zones, elevations)}
               for _, c in scored[:3]]
    destination = options[0] if options else None
    if area and (destination is None or (zones.high_ground_m is not None
                                         and area["area"]["distanceM"] * 1.25 < destination["place"]["distanceM"])):
        destination = area
        alternatives = options[:2]
    else:
        alternatives = options[1:3] + ([area] if area else [])

    route = None
    if destination:
        dest = destination.get("place") or destination["area"]
        cands = routing.candidates(origin, (dest["lat"], dest["lng"]), req.mode, rings or None)
        metrics = danger_metrics(sev, mod, [c["coordinates"] for c in cands])
        already_moderate = status != "outside" or hazard == "conflict"

        def cost(i: int) -> float:
            severe_m, moderate_m, _ = metrics[i]
            return cands[i]["distanceM"] + 25 * severe_m + (0 if already_moderate else 4 * moderate_m)

        best = min(range(len(cands)), key=cost)
        c, (severe_m, moderate_m, parts) = cands[best], metrics[best]
        avoids = severe_m < 20 if status != "inside_severe" else parts <= 1
        route = {
            "engine": c["engine"],
            "source": c["source"],
            "geometry": {"type": "LineString", "coordinates": c["coordinates"]},
            "distanceM": c["distanceM"], "durationS": c["durationS"], "steps": c["steps"],
            "nav": nav_summary(c["coordinates"], c["distanceM"], c["durationS"]),
            "avoidsDanger": avoids,
            "dangerM": {"severe": round(severe_m), "moderate": round(moderate_m)},
            "candidates": len(cands),
        }

    action, headline, now, steps = gd.plan(hazard, status)
    timeline = [(float(t), label) for t, label in zones.timeline]
    if destination and route:
        dest_name = (destination.get("place") or destination["area"])["name"]
        leave = LEAVE_AFTER_MIN.get(hazard, 0)
        minutes = max(1, round(route["durationS"] / 60))
        how = "on foot" if req.mode == "walk" else "by car"
        go = f"Go to {dest_name}: {fmt_distance(route['distanceM'])}, about {minutes} min {how}."
        if action == "shelter_in_place":
            go = f"If you are told to evacuate, go to {dest_name} ({minutes} min {how}), across the wind."
        elif status == "outside":
            go = f"If you need a safe place, the nearest suitable one is {dest_name} ({minutes} min {how})."
        steps.insert(min(len(steps), 4 if hazard == "earthquake" else 1), go)
        if action != "shelter_in_place":
            timeline.append((leave, f"Leave for {dest_name}."))
            timeline.append((round(leave + route["durationS"] / 60, 1), f"Arrive at {dest_name} ({minutes} min {how})."))
        first = zones.extra.get("firstWaveMin")
        if hazard == "tsunami" and status != "outside" and first is not None and route["durationS"] / 60 > first:
            steps.insert(0, "The first wave may arrive before you reach high ground. If the water is coming, "
                            "go up now: the third floor or higher of a sturdy concrete building.")
        if not route["avoidsDanger"]:
            steps.append("No route fully avoids the danger zone: keep to the route shown and move quickly through it.")
    timeline.sort(key=lambda x: x[0])

    sources = list(zones.sources)
    if places:
        sources.append(geodata.attribution(["places"]))
    response.headers.update(NO_STORE)
    return {
        "scenario": {
            "hazard": hazard, "hazardLabel": HAZARDS[hazard]["label"],
            "origin": {"lat": origin[0], "lng": origin[1]},
            "event": {"lat": event[0], "lng": event[1], "size": size, "params": params},
            "mode": req.mode, "simulated": True, "label": "SIMULATION, not a real alert",
            "model": zones.model, "sources": sources, "details": zones.extra,
        },
        "disclaimer": DISCLAIMER,
        "share": {"hash": share_hash(hazard, origin, event, size, params, req.mode),
                  "note": "URL fragment for a share link; browsers never send it to a server."},
        "affected": {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"level": level}, "geometry": gj}
            for level, gj in (("moderate", geo.geojson(mod)), ("severe", geo.geojson(sev))) if gj]},
        "growth": [{"tMinutes": t, "geometry": geo.geojson(gm)} for t, gm in growth],
        "cells": cells,
        "userStatus": status,
        "action": action,
        "actionLabel": gd.ACTION_LABEL[action],
        "headline": headline,
        "now": now,
        "guidance": steps,
        "destination": destination,
        "alternatives": alternatives,
        "route": route,
        "timeline": [{"tMinutes": round(t, 1), "label": label} for t, label in timeline],
    }
