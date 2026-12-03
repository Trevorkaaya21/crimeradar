"""Trip planning: get routes, score each at the time of travel, recommend one and explain it.

Every number in the answer comes from here, so the trip assistant and its number checker can quote
and verify them (`facts`).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from ..geo import Pt, haversine, in_seattle
from . import clock
from .clock import clock_label
from .recommend import RouteInput, recommend
from .riskmodel import GRID, RiskModel
from .routing import Route, Router, RoutingError, distinct

MAX_AVOID = 8
LIVE_AVOID_M = 60        # half the side of the square kept clear around a crime reported in the last hours
LIVE_END_M = 150         # a crime this close to the start or the destination cannot be avoided
BETTER_TIME_GAIN = 0.2          # suggest leaving at another time only if exposure drops by 20%+
ROLE_LABEL = {"best": "Recommended", "mid": "Moderate", "worst": "Most exposed"}


class TripError(ValueError):
    """Bad input (outside Seattle, same start and end); the message is safe to show."""


def _avoid_rings(model_hotspots: list[dict], start: Pt, end: Pt) -> list[list[Pt]]:
    keep = {GRID.cell(*start), GRID.cell(*end)}
    rings, seen = [], set()
    for h in model_hotspots:
        cell = GRID.cell(h["lat"], h["lng"])
        if cell < 0 or cell in keep or cell in seen:
            continue
        seen.add(cell)
        rings.append([(lat, lng) for lng, lat in GRID.ring(cell)])
        if len(rings) >= MAX_AVOID:
            break
    return rings


def live_rings(points: list[Pt], start: Pt, end: Pt) -> list[list[Pt]]:
    """Squares around crimes reported in the last hours (not the ones at the start or the destination)."""
    rings = []
    for lat, lng in points:
        if min(haversine((lat, lng), start), haversine((lat, lng), end)) <= LIVE_END_M:
            continue
        dlat = LIVE_AVOID_M / 110_540
        dlng = LIVE_AVOID_M / (111_320 * max(0.2, math.cos(math.radians(lat))))
        rings.append([(lat - dlat, lng - dlng), (lat - dlat, lng + dlng), (lat + dlat, lng + dlng),
                      (lat + dlat, lng - dlng), (lat - dlat, lng - dlng)])
    return rings[:MAX_AVOID]


def candidate_routes(router: Router, model: RiskModel, start: Pt, end: Pt, mode: str, lens: str,
                     depart: datetime, safer_detour: bool = True, avoid_points: list[Pt] | None = None) -> list[Route]:
    routes = router.routes(start, end, mode)
    live = live_rings(avoid_points or [], start, end)
    if (safer_detour or live) and routes:
        fastest = routes[0]
        scored = model.route_exposure(fastest.coords, fastest.duration, depart, lens, mode)
        # Live crimes come first: a route around a crime reported an hour ago matters more than a risky block.
        rings = (live + (_avoid_rings(scored.get("hotspots", []), start, end) if safer_detour else []))[:MAX_AVOID]
        safer = router.valhalla_avoiding(mode, start, end, rings)
        if safer is None and live:
            safer = router.valhalla_avoiding(mode, start, end, live)
        if safer and safer.duration > 0:
            merged = distinct([*routes, safer], limit=4)
            if any(r is safer for r in merged):
                # keep the detour: it is the one built to avoid the risky blocks
                others = [r for r in merged if r is not safer]
                routes = sorted([*others[:2], safer], key=lambda r: r.duration)
            else:
                routes = merged[:3]
    return routes


def plan_trip(router: Router, model: RiskModel, start: Pt, end: Pt, mode: str = "walk", lens: str = "walk",
              depart: datetime | None = None, preference: str = "balanced", safer_detour: bool = True,
              avoid_points: list[Pt] | None = None) -> dict:
    """Up to 3 scored routes. `avoid_points`: crimes reported in the last hours; a route around them is asked for."""
    if not (in_seattle(*start) and in_seattle(*end)):
        raise TripError("CrimeRadar covers Seattle only: both places must be inside the city.")
    if haversine(start, end) < 30:
        raise TripError("The start and the destination are the same place. Choose a destination farther away.")
    depart = depart or clock.now().replace(tzinfo=None)  # Seattle's clock, not the server's
    routes = candidate_routes(router, model, start, end, mode, lens, depart, safer_detour, avoid_points)
    if not routes:
        raise RoutingError("No route was found between these places.")
    return score_routes(model, routes, mode, lens, depart, preference)


def score_routes(model: RiskModel, routes: list[Route], mode: str, lens: str, depart: datetime,
                 preference: str) -> dict:
    scored = []
    for i, r in enumerate(routes):
        s = model.route_exposure(r.coords, r.duration, depart, lens, mode)
        scored.append((f"R{i + 1}", r, s))
    decision = recommend([RouteInput(rid, r.duration, r.distance, s["exposure"]) for rid, r, s in scored],
                         mode, preference)
    by_id = {d["id"]: d for d in decision["routes"]}
    fastest = min(scored, key=lambda x: x[1].duration)
    best_id = decision["recommendedId"]
    known = [x for x in scored if x[2]["exposure"] is not None]
    least_id = min(known, key=lambda x: (x[2]["exposure"], x[1].duration))[0] if known else None

    def risk(x):
        return x[2]["exposure"] if x[2]["exposure"] is not None else x[2].get("perKm", 0)

    if best_id is None:  # every route was empty (0 s), e.g. two points that snap to the same street corner
        raise RoutingError("These two places are too close together to plan a route between them.")
    roles = {best_id: "best"}
    best_risk = risk(next(x for x in scored if x[0] == best_id))
    others = sorted((x for x in scored if x[0] != best_id), key=risk, reverse=True)
    for i, x in enumerate(others):
        # "Most exposed" only for the route with the most exposure overall, never one below the pick
        roles[x[0]] = "worst" if i == 0 and risk(x) > best_risk else "mid"

    out = []
    for rid, r, s in scored:
        d = by_id[rid]
        tags = [ROLE_LABEL[roles[rid]]]
        if len(scored) > 1:
            if rid == decision["fastestId"]:
                tags.append("Fastest")
            if rid == least_id:
                tags.append("Least crime exposure")
            if not d["withinLimit"]:
                tags.append("Over your time limit")
        fastest_exp = fastest[2]["exposure"]
        if r.source == "valhalla-safer" and s["exposure"] is not None and fastest_exp is not None \
                and s["exposure"] < fastest_exp:
            tags.append("Avoids the riskiest blocks")   # only when the detour really has less exposure
        out.append({
            "id": rid,
            "role": roles[rid],
            "tags": tags,
            "source": r.source,
            "minutes": round(r.duration / 60),
            "durationS": round(r.duration),
            "distanceKm": round(r.distance / 1000, 2),
            "extraMinutes": round((r.duration - fastest[1].duration) / 60),
            "arriveAt": clock_label(depart + timedelta(seconds=r.duration)),
            "withinLimit": d["withinLimit"],
            "exposure": s["exposure"],
            "exposureVsFastestPercent": None if d["vsFastestPercent"] is None else round(d["vsFastestPercent"]),
            "score": s.get("score"),
            "level": s.get("level", "unknown"),
            "matched": s["matched"],
            "evidence": s.get("evidence"),
            "hotspots": s.get("hotspots", []),
            "hotspotsTotal": s.get("hotspotsTotal", len(s.get("hotspots", []))),
            "segments": s.get("segments", []),
            "steps": r.steps,
            "geometry": {"type": "LineString", "coordinates": [[round(lng, 6), round(lat, 6)] for lat, lng in r.coords]},
        })
    order = {"best": 0, "mid": 1, "worst": 2}
    out.sort(key=lambda x: (order[x["role"]], x["durationS"]))
    best = next(x for x in scored if x[0] == best_id)
    return {
        "mode": mode,
        "lens": lens,
        "preference": decision["preference"],
        "departure": {"at": depart.isoformat(timespec="minutes"), "label": clock_label(depart),
                      "dayType": "weekend" if depart.isoweekday() >= 6 else "weekday", "hour": depart.hour},
        "recommendedId": best_id,
        "fastestId": decision["fastestId"],
        "lowestExposureId": least_id,
        "maximumAllowedMinutes": None if decision["maximumAllowedSeconds"] is None
        else round(decision["maximumAllowedSeconds"] / 60),
        "explanation": decision["explanation"],
        "routes": out,
        "betterTime": better_time(model, best[1], depart, lens, mode),
        "dataNotes": model.data_notes(lens),
        "model": {"version": model.meta()["model"], "dataAsOf": model.meta()["dataAsOf"]},
    }


def timeline(model: RiskModel, route: Route, depart: datetime, lens: str, mode: str,
             hours: int = 6, step_min: int = 30) -> list[dict]:
    """Exposure of one route for departures every `step_min` minutes, for the time slider."""
    out = []
    for k in range(0, hours * 60 // step_min + 1):
        when = depart + timedelta(minutes=k * step_min)
        s = model.route_exposure(route.coords, route.duration, when, lens, mode)
        out.append({"leaveAt": when.isoformat(timespec="minutes"), "label": clock_label(when),
                    "exposure": s["exposure"], "score": s.get("score"), "level": s.get("level")})
    return out


def better_time(model: RiskModel, route: Route, depart: datetime, lens: str, mode: str) -> dict | None:
    """A departure in the next 3 hours with at least 20% less exposure on the same route, if any."""
    points = timeline(model, route, depart, lens, mode, hours=3, step_min=30)
    now = points[0]
    if now["exposure"] is None or now["exposure"] <= 0:
        return None
    best = min((p for p in points[1:] if p["exposure"] is not None), key=lambda p: p["exposure"], default=None)
    if best is None or best["exposure"] > now["exposure"] * (1 - BETTER_TIME_GAIN):
        return None
    return {"leaveAt": best["leaveAt"], "label": best["label"],
            "exposureDropPercent": round(100 * (now["exposure"] - best["exposure"]) / now["exposure"])}
