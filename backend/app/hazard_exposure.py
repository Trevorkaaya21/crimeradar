"""Relative hazard exposure per grid cell (0-100): the formula, and the built file the API reads.

The score says how exposed a cell is compared with other cells for the same hazard. It is NOT a
probability that anything happens there.

    zone    Z = 1.0 * s_high + 0.6 * s_moderate + 0.3 * s_low
            s_* = share of the cell covered by official hazard zones of that level. Shares are
            cumulative (s_high <= s_high+moderate <= s_any) so a higher level wins where zones
            overlap and Z <= 1. Where two sources map the same hazard (FEMA and the city's
            flood-prone areas), the larger share of any one source is used, not the sum.
    terrain T (0..1), per hazard:
            lowland L = 1 at sea level, falling linearly to 0 at 20 m (median land elevation of the
                        cell). Counts in full within 500 m of a mapped zone of the hazard, fading to
                        0 at 1 km (zone edges are modelled, so equally low ground right next to a
                        zone is also at risk; far from any zone, low ground alone means nothing,
                        e.g. a lakeshore and a tsunami).
            slope   S = 0 at 10 degrees, rising linearly to 1 at 30 degrees (90th percentile of
                        pixel slopes in the cell).
            tsunami, volcano (lahar): T = gated L
            flood (incl. rain-triggered landslides): T = max(gated L, S)
            earthquake (liquefaction, landslides): T = S
    hazard  H = 0.75 * Z + 0.25 * T
    access  A = distance to the nearest suitable safe place for the hazard, 0 at the door, 1 at
            3 km or more (none known: 1).
    score   = round(100 * H * (0.85 + 0.15 * A))
            so a far-away shelter raises exposure by at most 15 %, and a cell with no hazard
            footprint scores 0 however far the shelter is.
    level   high >= 50, moderate >= 20, low below.

File (built by backend/scripts/build_outlook_grid.py into config.backend_data(), never committed):

    cell_hazard_exposure.parquet  one row per land cell (water share <= 0.5) and scored hazard
        hazard, cell_id int32, score int16, level ('high', 'moderate', 'low'), zone float32 (Z),
        elevation_m float32 (median land elevation, null when unknown), in_city bool (null when
        unknown), factors (JSON text: zone, zoneShare, terrain, lowland, slope, access,
        elevationM, slopeDeg, zoneDistanceM, placeDistanceM, inCity)

City hazard layers (liquefaction, landslides, flood-prone areas, the tsunami models) cover only the
city, so a cell outside the city scoring low means "not mapped", not "safe": safe areas are picked
from cells inside the city only (when the build knew the city limits).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import numpy as np

from . import config
from .geo import EARTH_M
from .scoring.riskmodel import GRID

EXPOSURE_FILE = "cell_hazard_exposure.parquet"

LEVEL_WEIGHTS = {"high": 1.0, "moderate": 0.6, "low": 0.3}
ZONE_WEIGHT, TERRAIN_WEIGHT = 0.75, 0.25
ACCESS_SHARE = 0.15
LOWLAND_ZERO_M = 20.0
SLOPE_FROM_DEG, SLOPE_FULL_DEG = 10.0, 30.0
GATE_FULL_M, GATE_ZERO_M = 500.0, 1000.0
ACCESS_FULL_M = 3000.0
LEVEL_HIGH, LEVEL_MODERATE = 50, 20
LEVELS = {"high": LEVEL_HIGH, "moderate": LEVEL_MODERATE}
SCORED_HAZARDS = ("tsunami", "flood", "earthquake", "volcano")
TERRAIN_RULE = {"tsunami": "lowland", "volcano": "lowland", "flood": "lowland+slope", "earthquake": "slope"}
LAND_WATER_SHARE = 0.5     # cells more than half open water are not scored

# A "safe area" cell: no mapped zone of the hazard, score at most SAFE_MAX_SCORE, and at least this high.
SAFE_MAX_SCORE = 10
SAFE_MIN_ELEVATION_M = {"tsunami": 15, "flood": 5, "volcano": 15}


# ---- the formula (pure) ----------------------------------------------------------------------

def clamp01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def zone_factor(s_high: float, s_high_mod: float, s_all: float) -> float:
    """Shares are cumulative: s_high <= s_high_mod (high or moderate) <= s_all (any level)."""
    s_high, s_high_mod, s_all = clamp01(s_high), clamp01(s_high_mod), clamp01(s_all)
    s_high_mod, s_all = max(s_high_mod, s_high), max(s_all, s_high_mod, s_high)
    return clamp01(LEVEL_WEIGHTS["high"] * s_high
                   + LEVEL_WEIGHTS["moderate"] * (s_high_mod - s_high)
                   + LEVEL_WEIGHTS["low"] * (s_all - s_high_mod))


def lowland_factor(elev_m: float | None) -> float:
    if elev_m is None:
        return 0.0
    return clamp01(1.0 - elev_m / LOWLAND_ZERO_M)


def slope_factor(slope_deg: float | None) -> float:
    if slope_deg is None:
        return 0.0
    return clamp01((slope_deg - SLOPE_FROM_DEG) / (SLOPE_FULL_DEG - SLOPE_FROM_DEG))


def zone_gate(zone_dist_m: float | None) -> float:
    """1 within 500 m of a mapped zone, 0 beyond 1 km (or when the hazard has no zones)."""
    if zone_dist_m is None:
        return 0.0
    if zone_dist_m <= GATE_FULL_M:
        return 1.0
    return clamp01(1.0 - (zone_dist_m - GATE_FULL_M) / (GATE_ZERO_M - GATE_FULL_M))


def access_factor(place_dist_m: float | None) -> float:
    if place_dist_m is None:
        return 1.0
    return clamp01(place_dist_m / ACCESS_FULL_M)


def level_for(score: int) -> str:
    if score >= LEVEL_HIGH:
        return "high"
    if score >= LEVEL_MODERATE:
        return "moderate"
    return "low"


def exposure(hazard: str, s_high: float, s_high_mod: float, s_all: float, elev_m: float | None,
             slope_deg: float | None, zone_dist_m: float | None, place_dist_m: float | None) -> dict:
    """Score, level and the factors behind them for one cell and hazard."""
    rule = TERRAIN_RULE[hazard]
    z = zone_factor(s_high, s_high_mod, s_all)
    lowland = lowland_factor(elev_m) * zone_gate(zone_dist_m) if "lowland" in rule else 0.0
    slope = slope_factor(slope_deg) if "slope" in rule else 0.0
    t = max(lowland, slope)
    h = ZONE_WEIGHT * z + TERRAIN_WEIGHT * t
    a = access_factor(place_dist_m)
    score = round(100 * clamp01(h) * (1 - ACCESS_SHARE + ACCESS_SHARE * a))
    return {
        "score": score,
        "level": level_for(score),
        "factors": {
            "zone": round(z, 3),
            "zoneShare": {"high": round(s_high, 3), "moderate": round(max(s_high_mod - s_high, 0), 3),
                          "low": round(max(s_all - s_high_mod, 0), 3)},
            "terrain": round(t, 3),
            "lowland": round(lowland, 3),
            "slope": round(slope, 3),
            "access": round(a, 3),
            "elevationM": None if elev_m is None else round(elev_m, 1),
            "slopeDeg": None if slope_deg is None else round(slope_deg, 1),
            "zoneDistanceM": None if zone_dist_m is None else round(zone_dist_m),
            "placeDistanceM": None if place_dist_m is None else round(place_dist_m),
        },
    }


def is_safe_cell(hazard: str, score: int, zone: float, elevation_m: float | None, in_city: bool | None) -> bool:
    """A cell good enough to send people to for this hazard."""
    if score > SAFE_MAX_SCORE or zone > 0 or in_city is False:
        return False
    min_elev = SAFE_MIN_ELEVATION_M.get(hazard)
    return min_elev is None or (elevation_m is not None and elevation_m >= min_elev)


# ---- the built file --------------------------------------------------------------------------

class HazardCells:
    """Scored cells of one hazard, sorted by cell id."""

    def __init__(self, hazard: str, rows: list[dict]):
        rows = sorted(rows, key=lambda r: r["cell_id"])
        self.hazard = hazard
        self.cell_id = np.array([r["cell_id"] for r in rows], dtype=np.int32)
        self.score = np.array([r["score"] for r in rows], dtype=np.int16)
        self.level = [r["level"] for r in rows]
        self.factors = [r["factors"] for r in rows]  # JSON text, parsed when shown
        self.safe = np.array([is_safe_cell(hazard, r["score"], r["zone"], r.get("elevation_m"), r.get("in_city"))
                              for r in rows], dtype=bool)
        centers = [GRID.center(int(c)) for c in self.cell_id]
        self.lat = np.array([c[0] for c in centers], dtype=float)
        self.lng = np.array([c[1] for c in centers], dtype=float)

    def __len__(self) -> int:
        return len(self.cell_id)

    def index(self, cell_id: int | None) -> int | None:
        if cell_id is None or not len(self):
            return None
        i = int(np.searchsorted(self.cell_id, cell_id))
        return i if i < len(self) and self.cell_id[i] == cell_id else None

    def factors_at(self, i: int) -> dict:
        return json.loads(self.factors[i])


_lock = threading.Lock()
_cached: tuple[tuple, dict[str, HazardCells]] | None = None


def _signature(path: Path) -> tuple:
    try:
        st = path.stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return (str(path), None)


def _load() -> dict[str, HazardCells]:
    global _cached
    path = config.backend_data() / EXPOSURE_FILE
    sig = _signature(path)
    with _lock:
        if _cached is None or _cached[0] != sig:
            by_hazard: dict[str, list[dict]] = {}
            if path.exists():
                import pyarrow.parquet as pq
                for r in pq.read_table(path).to_pylist():
                    by_hazard.setdefault(r["hazard"], []).append(r)
            _cached = (sig, {h: HazardCells(h, rows) for h, rows in by_hazard.items()})
        return _cached[1]


def reload() -> None:
    global _cached
    with _lock:
        _cached = None


def available() -> bool:
    return bool(_load())


def hazards() -> list[str]:
    """Scored hazards present in the file, in SCORED_HAZARDS order."""
    data = _load()
    return [h for h in SCORED_HAZARDS if h in data]


def cells(hazard: str) -> HazardCells | None:
    return _load().get(hazard)


def cell_for(lat: float, lng: float) -> int | None:
    cell = GRID.cell(lat, lng)
    return None if cell < 0 else cell


def at_cell(cell_id: int | None) -> list[dict]:
    """[{hazard, score, level}] for one cell, in SCORED_HAZARDS order (water cells have none)."""
    out = []
    for hazard in hazards():
        hc = _load()[hazard]
        i = hc.index(cell_id)
        if i is not None:
            out.append({"hazard": hazard, "score": int(hc.score[i]), "level": hc.level[i]})
    return out


def _haversine(lat: float, lng: float, lats: np.ndarray, lngs: np.ndarray) -> np.ndarray:
    la1, lo1 = np.radians(lat), np.radians(lng)
    la2, lo2 = np.radians(lats), np.radians(lngs)
    h = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return 2 * EARTH_M * np.arcsin(np.sqrt(np.minimum(h, 1.0)))


def safe_cells_near(hazard: str, lat: float, lng: float, limit: int, spacing_m: float,
                    candidates: int = 300) -> list[tuple[int, float]]:
    """The nearest safe cells (index, distance m), at least spacing_m apart, nearest first."""
    hc = cells(hazard)
    if hc is None or not hc.safe.any():
        return []
    idx = np.nonzero(hc.safe)[0]
    dist = _haversine(lat, lng, hc.lat[idx], hc.lng[idx])
    order = np.argsort(dist, kind="stable")[:candidates]
    picked: list[tuple[int, float]] = []
    for j in order:
        i = int(idx[j])
        if any(_haversine(hc.lat[i], hc.lng[i], hc.lat[[k]], hc.lng[[k]])[0] < spacing_m for k, _ in picked):
            continue
        picked.append((i, float(dist[j])))
        if len(picked) >= limit:
            break
    return picked
