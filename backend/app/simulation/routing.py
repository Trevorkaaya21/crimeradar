"""Danger-aware route candidates for the simulator, from the app's shared Router (no API keys).

1. OSRM on routing.openstreetmap.de through app.scoring.routing.Router.routes(): the fastest route,
   OSRM's alternatives and two via-point detours (up to 3 distinct routes).
2. In parallel, when the user starts outside the severe zone and the zone is small enough (the FOSSGIS
   Valhalla server allows exclusion polygons up to about 10 km of circumference in total), Valhalla with
   the severe zone as `exclude_polygons` (Router.valhalla_avoiding).
3. If neither answers (or in offline mode), a straight line, flagged as such.

The caller scores every candidate by its length inside the danger zones and keeps the best. Only the
two end points (and the zone outline) are sent.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from ..geo import haversine, line_length
from ..scoring import routing as shared

log = logging.getLogger(__name__)

ROUTER_MODE = {"walk": "walk", "drive": "car"}
MAX_EXCLUDE_CIRCUMFERENCE_M = 9_500
SPEED_MPS = {"walk": 1.3, "drive": 8.0}  # straight-line fallback only
ENGINE = {"osrm": "osrm", "osrm-via": "osrm", "valhalla-safer": "valhalla"}


def get_router():
    """The shared Router (tests patch this)."""
    return shared.get_router()


def ring_circumference(ring: list[tuple[float, float]]) -> float:
    """Length in meters of a ring of (lat, lng)."""
    return line_length(ring)


def _candidate(route: shared.Route) -> dict:
    return {"engine": ENGINE.get(route.source, route.source), "source": route.source,
            "coordinates": [[round(lng, 6), round(lat, 6)] for lat, lng in route.coords],
            "distanceM": round(route.distance), "durationS": round(route.duration), "steps": list(route.steps),
            "excluded": route.source == "valhalla-safer"}


def straight_line(origin: tuple[float, float], dest: tuple[float, float], mode: str) -> dict:
    d = haversine(origin, dest)
    return {"engine": "straight_line", "source": "straight_line",
            "coordinates": [[origin[1], origin[0]], [dest[1], dest[0]]],
            "distanceM": round(d), "durationS": round(d * 1.3 / SPEED_MPS[mode]),
            "steps": [{"instruction": "Routing servers unavailable: head toward the destination shown on the map",
                       "distanceM": round(d), "lat": origin[0], "lng": origin[1]}], "excluded": False}


def candidates(origin: tuple[float, float], dest: tuple[float, float], mode: str,
               exclude: list[list[tuple[float, float]]] | None) -> list[dict]:
    """Every route candidate we can get; never raises. `exclude`: rings of (lat, lng) to avoid."""
    if exclude and sum(ring_circumference(r) for r in exclude) > MAX_EXCLUDE_CIRCUMFERENCE_M:
        exclude = None
    router = get_router()
    rmode = ROUTER_MODE[mode]
    found: list[dict] = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        plain = pool.submit(router.routes, origin, dest, rmode)
        avoiding = pool.submit(router.valhalla_avoiding, rmode, origin, dest, exclude) if exclude else None
        try:
            found.extend(_candidate(r) for r in plain.result())
        except Exception as exc:  # RoutingError, or anything unexpected from a shared server
            log.info("osrm request failed: %s", type(exc).__name__)
        if avoiding is not None:
            try:
                route = avoiding.result()
                if route is not None:
                    found.append(_candidate(route))
            except Exception as exc:
                log.info("valhalla request failed: %s", type(exc).__name__)
    return [c for c in found if len(c["coordinates"]) >= 2] or [straight_line(origin, dest, mode)]
