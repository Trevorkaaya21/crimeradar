"""Per-hazard danger-zone models for the simulator (see app/routers/simulate.py for the summary).

Each model returns `Zones`: the parts of the severe and the moderate zone (shapely polygons in lon/lat),
the growth of the danger over time for the animation, a short timeline and the data it used. Official
hazard-zone polygons come from app.geodata (tsunami inundation, liquefaction, flood zones, lahars);
ground elevation per grid cell from app.simulation.terrain.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely.geometry import box

from .. import geodata
from ..geo import SEATTLE
from ..scoring.riskmodel import GRID
from . import geometry as g
from . import terrain

Terrain = tuple[dict[int, float], set[int]]


@dataclass
class Zones:
    severe: list = field(default_factory=list)      # shapely polygons, lon/lat
    moderate: list = field(default_factory=list)
    # (minutes after the event, outline of the danger at that time), for the animation.
    growth: list[tuple[float, object]] = field(default_factory=list)
    timeline: list[tuple[float, str]] = field(default_factory=list)
    model: str = ""
    sources: list[str] = field(default_factory=list)
    # Direction the danger travels toward (downwind), degrees, when wind matters.
    downwind: float | None = None
    # Elevation threshold for "high ground" destinations (flood and tsunami).
    high_ground_m: float | None = None
    # Shown to the client in scenario.details.
    extra: dict = field(default_factory=dict)


DEFAULT_SIZE = {
    "earthquake": 6.8, "tsunami": 15_000, "flood": 3_000, "wildfire": 400, "hazmat": 400,
    "conflict": 800, "storm": 1_500, "heat": 6_000, "winter": 5_000, "air_quality": 4_000,
    "volcano": 3_000, "crime": 300, "other": 1_000,
}

# Hazard-zone sources (backend/scripts/build_hazard_zones.py).
TSUNAMI_SOURCES = {"cascadia": "seattle-tsunami-cascadia", "seattle_fault": "seattle-tsunami-seattle-fault"}
TSUNAMI_LABEL = {"cascadia": "M9 Cascadia subduction zone", "seattle_fault": "M7.5 Seattle Fault"}
TSUNAMI_FIRST_WAVE_MIN = {"cascadia": 90, "seattle_fault": 3}
TERRAIN_SOURCE = "AWS Terrain Tiles (Mapzen terrarium), elevation per grid cell"
REGION_BBOX = (SEATTLE["west"] - 0.13, SEATTLE["south"] - 0.09, SEATTLE["east"] + 0.13, SEATTLE["north"] + 0.09)


# ---- grid cells ----

_CELL_IDS = np.array(terrain.all_cells())
_CELL_LAT = np.array([GRID.center(c)[0] for c in _CELL_IDS])
_CELL_LNG = np.array([GRID.center(c)[1] for c in _CELL_IDS])


def cells_in(geom) -> list[int]:
    """Grid cells whose centre lies inside a lon/lat geometry."""
    if geom is None:
        return []
    return [int(c) for c in _CELL_IDS[shapely.contains_xy(geom, _CELL_LNG, _CELL_LAT)]]


def cells_within(lat: float, lng: float, radius_m: float, skip: set[int] | frozenset = frozenset()) -> list[int]:
    la1, lo1 = np.radians(lat), np.radians(lng)
    la2, lo2 = np.radians(_CELL_LAT), np.radians(_CELL_LNG)
    h = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    dist = 2 * 6_371_008.8 * np.arcsin(np.sqrt(np.minimum(h, 1.0)))
    return [int(c) for c in _CELL_IDS[dist <= radius_m] if int(c) not in skip]


def near_cells(cells: list[int], anchors: list[int], rows: int, cols: int) -> list[int]:
    """The cells within `rows` x `cols` grid steps of any anchor cell."""
    reach = {(a // 100 + dr) * 100 + (a % 100 + dc) for a in anchors
             for dr in range(-rows, rows + 1) for dc in range(-cols, cols + 1) if 0 <= a % 100 + dc < 100}
    return [c for c in cells if c in reach]


def cells_geom(cells: list[int]):
    """Union of grid cells, smoothed a little so the outline reads as terrain, not squares."""
    if not cells:
        return None
    boxes = []
    for c in cells:
        row, col = divmod(c, 100)
        s, w = GRID.lat0 + row * GRID.dlat, GRID.lng0 + col * GRID.dlng
        boxes.append(box(w, s, w + GRID.dlng, s + GRID.dlat))
    return g.smooth(shapely.union_all(boxes), grow_m=55, shrink_m=45, simplify_m=15)


# ---- official hazard zones ----

_zone_cache: dict[tuple, tuple[list, object]] = {}
_zone_lock = threading.Lock()


def zone_union(kinds: list[str], levels: list[str] | None = None, sources: list[str] | None = None):
    """Cleaned union of the hazard zones of these kinds (lon/lat), or None without rows.

    Union, close gaps of about 30 m, drop slivers under 3,000 m2, simplify about 12 m. Cached in memory
    until the zone files change.
    """
    zones = geodata.zones_in_bbox(REGION_BBOX, kinds=kinds, levels=levels, sources=sources)
    if not zones:
        return None
    geoms = [z.geometry for z in zones]
    key = (tuple(kinds), tuple(levels or ()), tuple(sources or ()))
    with _zone_lock:
        cached = _zone_cache.get(key)
        if cached is None or len(cached[0]) != len(geoms) or any(a is not b for a, b in zip(cached[0], geoms)):
            simplified = [shapely.simplify(gm, 0.0001, preserve_topology=True) for gm in geoms]
            merged = shapely.union_all([shapely.make_valid(gm) for gm in simplified])
            cleaned = g.smooth(g.polygons(merged), grow_m=30, shrink_m=30, simplify_m=12, min_area_m2=3_000)
            cached = _zone_cache[key] = (geoms, cleaned)
    return cached[1]


def clip(geom, area):
    if geom is None or area is None:
        return None
    return g.polygons(geom.intersection(area))


def hazard_zone_part(kinds: list[str], area, levels: list[str] | None = None, sources: list[str] | None = None):
    """Official zones of the given kinds clipped to `area`, or None."""
    return clip(zone_union(kinds, levels, sources), area)


# ---- models ----

def earthquake(lat, lng, magnitude, params, ground: Terrain | None) -> Zones:
    severe_km = 10 ** (0.5 * magnitude - 2.9)
    moderate_km = 10 ** (0.5 * magnitude - 2.0)
    z = Zones(model=(f"Intensity rings from magnitude: strong shaking (severe) within 10^(0.5M-2.9) km = "
                     f"{severe_km:.1f} km, noticeable damage (moderate) within 10^(0.5M-2.0) km = {moderate_km:.0f} km. "
                     "A rule of thumb, not a ShakeMap."))
    z.severe.append(g.circle(lat, lng, severe_km * 1000))
    moderate_ring = g.circle(lat, lng, moderate_km * 1000)
    z.moderate.append(moderate_ring)
    liquefaction = hazard_zone_part(["liquefaction"], moderate_ring, levels=["high"] if magnitude < 6.5 else None)
    if liquefaction is not None:
        (z.severe if magnitude >= 6 else z.moderate).append(liquefaction)
        z.sources.append("City of Seattle Environmentally Critical Areas: liquefaction-prone areas")
        z.model += (" Liquefaction-prone ground inside the moderate ring counts as severe from M6."
                    if magnitude >= 6 else " Liquefaction-prone ground counts as moderate.")
    shaking_s = max(5, round(2 ** (magnitude - 4) * 4))
    z.growth = [(0, g.circle(lat, lng, severe_km * 150)), (0.5, g.circle(lat, lng, severe_km * 1000))]
    z.timeline = [
        (0, f"M{magnitude:.1f} earthquake: shaking starts. Drop, cover, hold on."),
        (round(shaking_s / 60, 1), f"Shaking stops after about {shaking_s} s (simulated)."),
        (2, "Check for injuries and gas leaks. Leave damaged buildings by the stairs."),
        (30, "Aftershocks are likely for hours to days."),
    ]
    if magnitude >= 7:
        z.timeline.append((3, "A quake this strong can push a tsunami into Puget Sound: near the shore, go to high ground."))
    z.extra["magnitude"] = magnitude
    return z


def tsunami(lat, lng, radius_m, params, ground: Terrain | None) -> Zones:
    scenario = params.get("scenario") or "cascadia"
    reach = g.circle(lat, lng, radius_m)
    first = TSUNAMI_FIRST_WAVE_MIN[scenario]
    elevations, water = ground if ground else (None, set())
    z = Zones(high_ground_m=15)
    source = [TSUNAMI_SOURCES[scenario]]
    deep_all = zone_union(["tsunami_inundation"], levels=["high", "moderate"], sources=source)
    deep = clip(deep_all, reach)
    shallow = hazard_zone_part(["tsunami_inundation"], reach, levels=["low"], sources=source)
    in_reach = cells_within(lat, lng, radius_m, water)
    low_cells = [c for c in in_reach if elevations.get(c, 99) <= 10] if elevations else []
    if deep is not None:
        z.severe.append(deep)
        if shallow is not None:
            z.moderate.append(shallow)
        if low_cells:
            # Evacuation margin: low ground (<= 10 m) within about 1.2 km of the inundation zone.
            margin_geom = cells_geom(near_cells(low_cells, cells_in(deep_all), rows=5, cols=5))
            if margin_geom is not None:
                z.moderate.append(margin_geom)
            margin = "low ground (cell at most 10 m above sea level) within about 1.2 km of it"
        else:
            margin = "nothing else"
        z.model = (f"WA DNR tsunami inundation model for the {TSUNAMI_LABEL[scenario]} scenario, within "
                   f"{radius_m / 1000:.0f} km of the event: water deeper than 1 ft is severe; up to 1 ft, and {margin}, "
                   "is moderate (the margin officials ask people to leave).")
        z.sources.append(f"Washington Geological Survey (WA DNR) tsunami inundation, {TSUNAMI_LABEL[scenario]} "
                         "scenario, via City of Seattle Open Data")
        z.growth = [(t, part) for t, f in ((0, 0.25), (first * 0.5, 0.6), (first, 1.0))
                    if (part := clip(deep_all, g.circle(lat, lng, radius_m * f))) is not None]
    elif elevations:
        severe_geom = cells_geom([c for c in low_cells if elevations[c] <= 5])
        moderate_geom = cells_geom([c for c in low_cells if elevations[c] > 5])
        z.severe.extend(p for p in [severe_geom] if p is not None)
        z.moderate.extend(p for p in [moderate_geom] if p is not None)
        z.model = (f"Low ground within {radius_m / 1000:.0f} km of the event: grid cells at most 5 m above sea "
                   "level are severe, 5-10 m moderate (AWS Terrain Tiles).")
        z.growth = [(t, p) for t, f in ((0, 0.25), (first * 0.5, 0.6), (first, 1.0))
                    if (p := cells_geom([c for c in low_cells if elevations[c] <= 5
                                         and g.meters(lat, lng, *terrain.cell_center(c)) <= radius_m * f])) is not None]
    else:
        z.severe.append(g.circle(lat, lng, radius_m * 0.25))
        z.moderate.append(g.circle(lat, lng, radius_m * 0.5))
        z.model = "No terrain or inundation data available: rings around the event (25 % and 50 % of the reach)."
        z.growth = [(0, g.circle(lat, lng, radius_m * 0.1)), (first, g.circle(lat, lng, radius_m * 0.25))]
    if elevations:
        z.sources.append(TERRAIN_SOURCE)
    z.timeline = [
        (0, f"{TSUNAMI_LABEL[scenario]} earthquake: strong shaking, then a tsunami is on its way."),
        (first, f"First wave reaches the shore near the event (simulated, about {first} min)."),
        (first + 60, "More waves keep coming for hours. The first is often not the largest."),
    ]
    z.extra["firstWaveMin"] = first
    z.extra["scenario"] = scenario
    return z


def flood(lat, lng, radius_m, params, ground: Terrain | None) -> Zones:
    depth = float(params.get("depthM") or 3.0)
    reach = g.circle(lat, lng, radius_m)
    elevations, water = ground if ground else (None, set())
    z = Zones()
    if elevations:
        base_cell = terrain.cell_at(lat, lng)
        base = elevations.get(base_cell, 0.0) if base_cell is not None else 0.0
        cells = cells_within(lat, lng, radius_m, water)
        severe = [c for c in cells if elevations.get(c, 999) <= base + depth * 0.5]
        moderate = [c for c in cells if base + depth * 0.5 < elevations.get(c, 999) <= base + depth]
        z.severe.extend(p for p in [cells_geom(severe)] if p is not None)
        z.moderate.extend(p for p in [cells_geom(moderate)] if p is not None)
        z.growth = [(0, p) for p in [cells_geom([c for c in cells if elevations.get(c, 999) <= base + depth * 0.2])]
                    if p is not None]
        z.growth += [(30, p) for p in [cells_geom(severe)] if p is not None]
        z.growth += [(90, p) for p in [cells_geom(severe + moderate)] if p is not None]
        z.high_ground_m = base + depth + 5
        z.model = (f"Water rises {depth:g} m above the ground at the event ({base:.0f} m above sea level) within "
                   f"{radius_m / 1000:.1f} km: cells up to {depth * 0.5:g} m above it are severe, up to {depth:g} m "
                   "moderate (AWS Terrain Tiles, elevation per grid cell).")
        z.sources.append(TERRAIN_SOURCE)
    else:
        z.severe.append(g.circle(lat, lng, radius_m * 0.4))
        z.moderate.append(reach)
        z.growth = [(0, g.circle(lat, lng, radius_m * 0.15)), (90, reach)]
        z.model = "No terrain data available: rings around the event (40 % severe, 100 % moderate)."
    mapped = hazard_zone_part(["flood_zone"], reach)
    if mapped is not None:
        z.moderate.append(mapped)
        z.sources.append("FEMA National Flood Hazard Layer and City of Seattle flood-prone areas")
        z.model += " Mapped flood zones within the reach are moderate too."
    z.timeline = [
        (0, "Heavy rain: the river starts to rise."),
        (30, f"Low ground floods (simulated, about {depth * 0.5:g} m of water)."),
        (90, f"Flood peaks about {depth:g} m above normal (simulated)."),
    ]
    return z


def _wind(params) -> tuple[float, float]:
    """(direction the wind blows from, km/h); defaults to Seattle's common southwest wind."""
    wind_from = params.get("windDeg")
    wind_kmh = params.get("windKmh")
    return float(225 if wind_from is None else wind_from) % 360, float(20 if wind_kmh is None else wind_kmh)


def wildfire(lat, lng, radius_m, params, ground: Terrain | None) -> Zones:
    wind_from, wind_kmh = _wind(params)
    downwind = (wind_from + 180) % 360
    ros = 5 + 1.5 * wind_kmh                   # forward rate of spread, m/min
    lb = 1 + wind_kmh / 20                     # length-to-breadth ratio

    def front(t: float, grow: float = 1.0):
        head = radius_m + ros * t * grow
        back = radius_m + 0.15 * ros * t
        a = (head + back) / 2
        b = max(radius_m, a / lb * (1.3 if grow > 1 else 1))
        return g.ellipse(lat, lng, a, b, downwind, center_offset_m=(head - back) / 2)

    z = Zones(downwind=downwind)
    z.severe.append(front(60))
    z.moderate.append(front(60, grow=2.2))
    z.moderate.append(g.circle(lat, lng, radius_m * 3))
    z.growth = [(t, front(t)) for t in (0, 15, 30, 60)]
    z.model = (f"Wind-driven ellipse: the head moves downwind ({downwind:.0f} deg) at 5 + 1.5 x wind = {ros:.0f} m/min, "
               f"the back at 15 % of that, length-to-breadth 1 + wind/20 = {lb:.1f}. Severe: fire area after 60 min; "
               "moderate: embers and smoke up to 2.2 x as far downwind.")
    z.timeline = [
        (0, f"Fire starts; wind {wind_kmh:.0f} km/h from {wind_from:.0f} deg."),
        (15, f"Fire front about {(radius_m + ros * 15) / 1000:.1f} km downwind (simulated)."),
        (30, f"Fire front about {(radius_m + ros * 30) / 1000:.1f} km downwind; embers start spot fires ahead."),
        (60, f"Fire front about {(radius_m + ros * 60) / 1000:.1f} km downwind (simulated)."),
    ]
    z.extra.update(windFrom=wind_from, windKmh=wind_kmh, rosMPerMin=ros)
    return z


def hazmat(lat, lng, radius_m, params, ground: Terrain | None) -> Zones:
    wind_from, wind_kmh = _wind(params)
    downwind = (wind_from + 180) % 360
    wf = min(2.0, max(0.6, wind_kmh / 15))
    near_len, far_len = radius_m * 4 * wf, radius_m * 14 * wf
    z = Zones(downwind=downwind)
    z.severe.append(g.plume(lat, lng, radius_m, near_len, radius_m * 1.3, downwind))
    z.moderate.append(g.plume(lat, lng, radius_m * 1.5, far_len, radius_m * 3.5, downwind))
    speed = max(wind_kmh, 3) * 1000 / 60      # m/min the plume front travels
    z.growth = [(t, g.plume(lat, lng, radius_m, max(radius_m * 1.2, min(far_len, speed * t)),
                            radius_m * 3.5 * min(1, speed * t / far_len) + radius_m, downwind))
                for t in (0, 2, 5, 10, 20)]
    reach_min = far_len / speed
    z.model = (f"Isolation circle of {radius_m:.0f} m plus a downwind plume ({downwind:.0f} deg): severe "
               f"{near_len / 1000:.1f} km long, moderate {far_len / 1000:.1f} km (scaled by wind {wind_kmh:.0f} km/h), "
               "in the style of the Emergency Response Guidebook's isolation and protective-action zones.")
    z.timeline = [
        (0, "Chemical release reported."),
        (round(near_len / speed, 1), f"Plume reaches {near_len / 1000:.1f} km downwind (simulated)."),
        (round(reach_min, 1), f"Plume reaches {far_len / 1000:.1f} km downwind (simulated)."),
    ]
    z.extra.update(windFrom=wind_from, windKmh=wind_kmh)
    return z


def conflict(lat, lng, radius_m, params, ground: Terrain | None) -> Zones:
    z = Zones()
    z.severe.append(g.circle(lat, lng, radius_m))
    z.moderate.append(g.circle(lat, lng, radius_m * 3))
    z.growth = [(0, g.circle(lat, lng, radius_m * 0.3)), (1, g.circle(lat, lng, radius_m))]
    z.model = (f"Target area of {radius_m:.0f} m (severe) and a {radius_m * 3 / 1000:.1f} km blast and debris area "
               "(moderate). Going underground nearby beats running through the open.")
    z.timeline = [
        (0, "Air-raid warning: sirens and phone alerts."),
        (1, "Get underground now: bomb shelter, bunker or underground station."),
        (15, "Stay underground until the official all-clear."),
    ]
    return z


def storm(lat, lng, radius_m, params, ground: Terrain | None) -> Zones:
    wind_from, _ = _wind(params)
    track = (wind_from + 180) % 360
    z = Zones(downwind=track)
    z.severe.append(g.ellipse(lat, lng, radius_m * 1.8, max(150, radius_m * 0.22), track,
                              center_offset_m=radius_m * 1.2))
    z.moderate.append(g.circle(lat, lng, radius_m * 2.5))
    z.growth = [(0, g.circle(lat, lng, radius_m * 0.3)), (10, g.circle(lat, lng, radius_m * 2.5))]
    z.model = (f"Storm cell {radius_m * 2.5 / 1000:.1f} km across (moderate) with a damage path along its track "
               f"({track:.0f} deg), {radius_m * 3.6 / 1000:.1f} km long (severe).")
    z.timeline = [(0, "Severe storm warning issued."), (10, "Storm core arrives (simulated)."),
                  (40, "Storm moves on; downed lines and debris remain.")]
    return z


def _rings(lat, lng, radius_m, inner: float, label: str, timeline) -> Zones:
    z = Zones()
    z.severe.append(g.circle(lat, lng, radius_m * inner))
    z.moderate.append(g.circle(lat, lng, radius_m))
    z.growth = [(0, g.circle(lat, lng, radius_m * inner * 0.5)), (timeline[1][0], g.circle(lat, lng, radius_m))]
    z.model = (f"{label}: severe within {radius_m * inner / 1000:.1f} km of the centre, moderate within "
               f"{radius_m / 1000:.1f} km.")
    z.timeline = timeline
    return z


def heat(lat, lng, radius_m, params, ground: Terrain | None) -> Zones:
    return _rings(lat, lng, radius_m, 0.45, "Heat island", [
        (0, "Extreme heat warning: over 35 C (95 F) expected."), (180, "Hottest part of the afternoon (simulated)."),
        (480, "Little relief overnight in the city core.")])


def winter(lat, lng, radius_m, params, ground: Terrain | None) -> Zones:
    return _rings(lat, lng, radius_m, 0.4, "Ice storm", [
        (0, "Winter storm warning: freezing rain and snow."), (60, "Roads ice over; power cuts start (simulated)."),
        (360, "Cold continues overnight.")])


def air_quality(lat, lng, radius_m, params, ground: Terrain | None) -> Zones:
    wind_from, _ = _wind(params)
    downwind = (wind_from + 180) % 360
    z = Zones(downwind=downwind)
    z.severe.append(g.circle(lat, lng, radius_m * 0.35))
    z.moderate.append(g.plume(lat, lng, radius_m, radius_m * 2.5, radius_m * 1.2, downwind))
    z.growth = [(0, g.circle(lat, lng, radius_m * 0.2)), (60, g.circle(lat, lng, radius_m))]
    z.model = (f"Smoke: very unhealthy air within {radius_m * 0.35 / 1000:.1f} km (severe), unhealthy air drifting "
               f"downwind ({downwind:.0f} deg) up to {radius_m * 2.5 / 1000:.1f} km (moderate).")
    z.timeline = [(0, "Air quality alert: smoke moving in."), (60, "Air is unhealthy for everyone (simulated)."),
                  (240, "Smoke lingers until the wind changes.")]
    return z


def volcano(lat, lng, radius_m, params, ground: Terrain | None) -> Zones:
    wind_from, _ = _wind(params)
    downwind = (wind_from + 180) % 360
    z = Zones(downwind=downwind)
    z.severe.append(g.circle(lat, lng, radius_m))
    z.moderate.append(g.plume(lat, lng, radius_m, radius_m * 6, radius_m * 1.5, downwind))
    lahar = hazard_zone_part(["lahar"], g.circle(lat, lng, radius_m * 10))
    if lahar is not None:
        z.severe.append(lahar)
        z.sources.append("USGS and Washington Geological Survey lahar zones, via City of Seattle Open Data")
    z.growth = [(0, g.circle(lat, lng, radius_m * 0.5)), (30, g.circle(lat, lng, radius_m))]
    z.model = (f"Blast and lahar area of {radius_m / 1000:.1f} km (severe) and ashfall drifting downwind "
               f"({downwind:.0f} deg) up to {radius_m * 6 / 1000:.0f} km (moderate).")
    z.timeline = [(0, "Eruption."), (30, "Ash starts falling downwind (simulated)."),
                  (120, "Lahars can flow down river valleys for hours.")]
    return z


def other(lat, lng, radius_m, params, ground: Terrain | None) -> Zones:
    return _rings(lat, lng, radius_m * 2.5, 0.4, "Incident area", [
        (0, "Emergency reported."), (5, "Responders set up a cordon (simulated)."), (60, "Area stays closed.")])


MODELS = {
    "earthquake": earthquake, "tsunami": tsunami, "flood": flood, "wildfire": wildfire, "hazmat": hazmat,
    "conflict": conflict, "storm": storm, "heat": heat, "winter": winter, "air_quality": air_quality,
    "volcano": volcano, "crime": other, "other": other,
}
TERRAIN_HAZARDS = ("tsunami", "flood")


def build(hazard: str, lat: float, lng: float, size: float, params: dict,
          ground: Terrain | None = None) -> Zones:
    """Run one hazard model. `ground` is (elevations, water cells) for flood and tsunami, or None."""
    return MODELS[hazard](lat, lng, size, params, ground if hazard in TERRAIN_HAZARDS else None)
