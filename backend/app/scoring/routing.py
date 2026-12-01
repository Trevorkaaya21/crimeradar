"""Street routes from free public servers (no API key):

- OSRM run by FOSSGIS (routing.openstreetmap.de): the fastest route plus alternatives, and two
  via-point detours when OSRM finds fewer than 3 routes.
- Valhalla run by FOSSGIS: a "safer detour" that avoids the riskiest blocks of the fastest route
  (exclude_polygons), so there is a real lower-risk option to compare even when OSRM has none.

Both are shared community servers: requests are cached and kept small. Point a self-hosted OSRM or
Valhalla at OSRM_URL / VALHALLA_URL for heavy use (the 1,000-trip simulation does).
"""

from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import dataclass, field
from threading import Lock

import httpx

from .. import config
from ..geo import Pt, densify, haversine

PROFILES = {"walk": "routed-foot", "bike": "routed-bike", "car": "routed-car"}
VALHALLA_COSTING = {"walk": "pedestrian", "bike": "bicycle", "car": "auto"}
TIMEOUT = httpx.Timeout(15.0, connect=5.0)
COMPASS = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"]


class RoutingError(RuntimeError):
    """The routing service failed or found nothing; the message is safe to show to users."""


@dataclass
class Route:
    coords: list[Pt]
    duration: float          # seconds
    distance: float          # meters
    steps: list[dict] = field(default_factory=list)
    source: str = "osrm"     # osrm | osrm-via | valhalla-safer


def _compass(b: float | None) -> str:
    return COMPASS[round((b or 0) / 45) % 8]


def describe_step(step: dict) -> str:
    man = step.get("maneuver", {})
    kind, mod, exit_ = man.get("type"), man.get("modifier"), man.get("exit")
    road = step.get("name") or step.get("ref") or ""
    onto, on = (f" onto {road}", f" on {road}") if road else ("", "")
    turn = "Go straight" if mod == "straight" else "Make a U-turn" if mod == "uturn" else f"Turn {mod or ''}".strip()
    if kind == "depart":
        return f"Head {_compass(man.get('bearing_after'))}{on}"
    if kind == "arrive":
        return f"Arrive at the destination, on the {mod}" if mod and mod != "straight" else "Arrive at the destination"
    if kind in ("new name", "continue"):
        return f"Continue{onto or ' straight'}"
    if kind == "end of road":
        return f"At the end of the road, {turn.lower()}{onto}"
    if kind == "fork":
        return f"At the fork, keep {(mod or 'straight').replace('slight ', '')}{onto}"
    if kind == "merge":
        return f"Merge{onto}"
    if kind in ("roundabout", "rotary", "exit roundabout", "exit rotary"):
        return f"At the roundabout, take exit {exit_}{onto}" if exit_ else f"Go through the roundabout{onto}"
    return f"{turn}{onto}"


def _osrm_route(rt: dict, source: str) -> Route:
    coords = [(lat, lng) for lng, lat in rt["geometry"]["coordinates"]]
    steps, legs = [], rt.get("legs", [])
    for li, leg in enumerate(legs):
        for s in leg.get("steps", []):
            t = s["maneuver"]["type"]
            if (t == "arrive" and li < len(legs) - 1) or (t == "depart" and li > 0):
                continue  # a via point is not a real turn
            lng, lat = s["maneuver"]["location"]
            steps.append({"instruction": describe_step(s), "distanceM": round(s["distance"]), "lat": lat, "lng": lng})
    return Route(coords, rt["duration"], rt["distance"], steps, source)


def decode_polyline6(encoded: str) -> list[Pt]:
    coords, index, lat, lng = [], 0, 0, 0
    while index < len(encoded):
        for i in range(2):
            shift = result = 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if i == 0:
                lat += delta
            else:
                lng += delta
        coords.append((lat / 1e6, lng / 1e6))
    return coords


class Router:
    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=TIMEOUT, headers={"User-Agent": config.USER_AGENT})
        self._cache: OrderedDict[str, list[Route]] = OrderedDict()
        self._lock = Lock()

    def _get(self, url: str, params: dict | None = None) -> dict:
        if config.offline():
            raise RoutingError("Routing is turned off (offline mode).")
        try:
            r = self.client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise RoutingError("The routing service did not answer. Try again in a moment.") from exc
        if r.status_code == 429:
            raise RoutingError("The routing service is busy. Try again in a moment.")
        if r.status_code >= 400:
            raise RoutingError(f"The routing service failed (HTTP {r.status_code}).")
        return r.json()

    def osrm(self, mode: str, points: list[Pt], alternatives: bool) -> list[Route]:
        coords = ";".join(f"{lng:.6f},{lat:.6f}" for lat, lng in points)
        url = f"{config.OSRM_URL}/{PROFILES[mode]}/route/v1/driving/{coords}"
        body = self._get(url, {"overview": "full", "geometries": "geojson", "steps": "true",
                               "alternatives": "3" if alternatives else "false"})
        if body.get("code") != "Ok" or not body.get("routes"):
            raise RoutingError("No route was found between these places.")
        source = "osrm" if len(points) == 2 else "osrm-via"
        return [_osrm_route(rt, source) for rt in body["routes"]]

    def valhalla_avoiding(self, mode: str, start: Pt, end: Pt, avoid: list[list[Pt]]) -> Route | None:
        """One route that avoids the given rings (each a closed list of (lat, lng)); None on failure."""
        if not avoid or config.offline():
            return None
        req = {
            "locations": [{"lat": start[0], "lon": start[1]}, {"lat": end[0], "lon": end[1]}],
            "costing": VALHALLA_COSTING[mode],
            "exclude_polygons": [[[lng, lat] for lat, lng in ring] for ring in avoid],
            "units": "kilometers",
            "directions_options": {"units": "kilometers"},
        }
        try:
            r = self.client.post(f"{config.VALHALLA_URL}/route", json=req)
            if r.status_code >= 400:
                return None
            trip = r.json()["trip"]
        except (httpx.HTTPError, KeyError, ValueError):
            return None
        coords: list[Pt] = []
        steps: list[dict] = []
        for leg in trip.get("legs", []):
            shape = decode_polyline6(leg["shape"])
            for man in leg.get("maneuvers", []):
                lat, lng = shape[min(man.get("begin_shape_index", 0), len(shape) - 1)]
                steps.append({"instruction": man.get("instruction", ""), "distanceM": round(man.get("length", 0) * 1000),
                              "lat": lat, "lng": lng})
            coords.extend(shape if not coords else shape[1:])
        summary = trip.get("summary", {})
        return Route(coords, float(summary.get("time", 0)), float(summary.get("length", 0)) * 1000, steps,
                     "valhalla-safer")

    def routes(self, start: Pt, end: Pt, mode: str = "walk") -> list[Route]:
        """Up to 3 distinct routes, quickest first (OSRM alternatives + via-point detours)."""
        key = f"{mode}|{start[0]:.5f},{start[1]:.5f}|{end[0]:.5f},{end[1]:.5f}"
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        found = self.osrm(mode, [start, end], True)
        straight = haversine(start, end)
        degraded = False
        if len(found) < 3 and straight > 350:
            for via in via_points(start, end, straight):
                try:
                    found.extend(self.osrm(mode, [start, via, end], False)[:1])
                except RoutingError:
                    degraded = True  # a detour call failed (e.g. the shared server said 429)
        result = distinct(found)
        if degraded:
            return result  # not cached, so the next ask can get the full set of options
        with self._lock:
            self._cache[key] = result
            while len(self._cache) > 256:
                self._cache.popitem(last=False)
        return result


def via_points(start: Pt, end: Pt, straight: float) -> list[Pt]:
    """Two points either side of the midpoint, for detour alternatives."""
    mid_lat, mid_lng = (start[0] + end[0]) / 2, (start[1] + end[1]) / 2
    ky = 111_320.0
    kx = ky * math.cos(math.radians(mid_lat))
    dx, dy = (end[1] - start[1]) * kx, (end[0] - start[0]) * ky
    length = math.hypot(dx, dy) or 1
    off = min(1200.0, max(160.0, straight * 0.22))
    px, py = -dy / length * off, dx / length * off
    return [(mid_lat + s * py / ky, mid_lng + s * px / kx) for s in (1, -1)]


def _keys(coords: list[Pt]) -> set[tuple[int, int]]:
    out = set()
    for (lat, lng), _ in densify(coords, 20):
        ky, kx = round(lat / 0.0003), round(lng / 0.0004)
        out.update((ky + a, kx + b) for a in (-1, 0, 1) for b in (-1, 0, 1))
    return out


def similarity(a: list[Pt], b: list[Pt]) -> float:
    """Share of route a that runs along route b (0..1)."""
    keys = _keys(b)
    pts = densify(a, 40)
    if not pts:
        return 1.0
    return sum((round(p[0] / 0.0003), round(p[1] / 0.0004)) in keys for p, _ in pts) / len(pts)


def distinct(routes: list[Route], limit: int = 3) -> list[Route]:
    if not routes:
        return []
    fastest = min(r.duration for r in routes)
    unique: list[Route] = []
    for r in sorted(routes, key=lambda r: r.duration):
        if r.duration > fastest * 1.7 + 120:
            continue
        if any(similarity(r.coords, u.coords) > 0.85 for u in unique):
            continue
        unique.append(r)
    return unique[:limit]


_router: Router | None = None


def get_router() -> Router:
    global _router
    if _router is None:
        _router = Router()
    return _router
