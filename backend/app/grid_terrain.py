"""Ground height, slope and open water per cell of the shared grid (app.scoring.riskmodel.GRID).

Shared helper, not tied to the outlook: the outlook's exposure build writes the file, and anything
else that needs ground height per grid cell (the disaster simulator, for example) can read it with
`load()` or `elevations()` instead of fetching terrain tiles itself.

File (built by backend/scripts/build_outlook_grid.py into config.backend_data(), never committed):

    cell_terrain.parquet  one row per grid cell that has terrain pixels
        cell_id int32 (row * 100 + col), elev_median float32 (metres above sea level, land pixels
        only; null for all-water cells), elev_min float32, slope_p90 float32 (degrees, 90th
        percentile of pixel slopes on land), water_share float32 (0..1, share of pixels that are
        open water), in_city bool (cell centre inside Seattle city limits; null when unknown)

Source: AWS Terrain Tiles (Mapzen terrarium PNGs, open data on AWS, no key), zoom 13 (~10 m pixels
in Seattle). Terrarium decoding: elevation_m = R * 256 + G + B / 256 - 32768.
"""

from __future__ import annotations

import math
import threading
from pathlib import Path

import numpy as np

from . import config
from .scoring.riskmodel import GRID

TERRAIN_FILE = "cell_terrain.parquet"
TILE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
TILE_SIZE = 256
ZOOM = 13
WATER_MAX_M = 0.3          # at or below this, a pixel is Puget Sound
FLAT_DEG = 0.05            # a pixel this flat with all 8 neighbours this flat is a lake surface
TERRAIN_ATTRIBUTION = ("Terrain Tiles: Mapzen, USGS 3DEP, NASA SRTM, NOAA ETOPO1 and coastal DEMs, and others "
                       "(https://github.com/tilezen/joerd/blob/master/docs/attribution.md)")
TERRAIN_LICENSE = ("Open data on AWS (registry.opendata.aws/terrain-tiles); sources include USGS 3DEP (public "
                   "domain), NASA SRTM, GMTED, NOAA ETOPO1 and NOAA coastal DEMs")


# ---- tiles (pure helpers) --------------------------------------------------------------------

def tile_xy(lat: float, lng: float, z: int = ZOOM) -> tuple[float, float]:
    """Fractional Web Mercator tile coordinates of a point."""
    n = 2 ** z
    x = (lng + 180.0) / 360.0 * n
    y = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
    return x, y


def tile_range(bbox, z: int = ZOOM) -> tuple[int, int, int, int]:
    """(x0, y0, x1, y1) inclusive tile range covering (west, south, east, north)."""
    west, south, east, north = bbox
    x0, y0 = (int(v) for v in tile_xy(north, west, z))
    x1, y1 = (int(v) for v in tile_xy(south, east, z))
    return x0, y0, x1, y1


def decode_terrarium(rgb: np.ndarray) -> np.ndarray:
    """Terrarium pixels (H x W x 3, uint8) -> metres."""
    rgb = rgb.astype(np.float64)
    return rgb[..., 0] * 256.0 + rgb[..., 1] + rgb[..., 2] / 256.0 - 32768.0


def _segment_quantile(values: np.ndarray, starts: np.ndarray, counts: np.ndarray, q: float) -> np.ndarray:
    """Linear-interpolated quantile (numpy's default) of each sorted segment values[start:start+count]."""
    pos = q * (counts - 1)
    lo = np.floor(pos).astype(np.int64)
    hi = np.minimum(lo + 1, counts - 1)
    frac = pos - lo
    return values[starts + lo] + (values[starts + hi] - values[starts + lo]) * frac


def cell_terrain(elev: np.ndarray, x0: int, y0: int, z: int = ZOOM, grid=GRID) -> dict[str, np.ndarray]:
    """Per grid cell statistics of an elevation mosaic whose top-left tile is (x0, y0) at zoom z.

    Returns arrays of equal length: cell_id, elev_median, elev_min, slope_p90 (NaN for all-water
    cells) and water_share.
    """
    h, w = elev.shape
    n = 2 ** z
    px = (np.arange(w) + 0.5) / TILE_SIZE + x0
    py = (np.arange(h) + 0.5) / TILE_SIZE + y0
    lng = px / n * 360.0 - 180.0
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * py / n))))
    # Web Mercator pixels are square on the ground: 156543.03 m * cos(lat) / 2^z.
    pixel_m = 156543.03392 * np.cos(np.radians(lat)) / n
    dz_dy, dz_dx = np.gradient(elev)
    slope = np.degrees(np.arctan(np.hypot(dz_dx, dz_dy) / pixel_m[:, None]))
    # Water: at or below sea level (Puget Sound), or hydro-flattened lake surfaces (a pixel and its
    # 8 neighbours flat to within ~1 cm per pixel; terrarium steps are 4 mm).
    flat = slope < FLAT_DEG
    flat_nb = flat.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            flat_nb &= np.roll(np.roll(flat, dy, axis=0), dx, axis=1)
    water = (elev <= WATER_MAX_M) | flat_nb

    col = np.floor((lng - grid.lng0) / grid.dlng).astype(np.int64)
    row = np.floor((lat - grid.lat0) / grid.dlat).astype(np.int64)
    cols, rows = np.meshgrid(col, row)
    ok = (cols >= 0) & (cols < grid.cols) & (rows >= 0) & (rows < grid.rows)
    cell = (rows * 100 + cols)[ok]
    elev_ok, slope_ok, water_ok = elev[ok], slope[ok], water[ok]

    total = np.bincount(cell, minlength=grid.rows * 100)
    wet = np.bincount(cell, weights=water_ok.astype(float), minlength=grid.rows * 100)
    ids = np.nonzero(total)[0]
    out = {"cell_id": ids.astype(np.int32), "water_share": (wet[ids] / total[ids]).astype(np.float32)}

    land = ~water_ok
    stats = {k: np.full(grid.rows * 100, np.nan) for k in ("elev_median", "elev_min", "slope_p90")}
    if land.any():
        lc, le, ls = cell[land], elev_ok[land], slope_ok[land]
        order = np.lexsort((le, lc))
        cells_e, vals_e = lc[order], le[order]
        uniq, starts, counts = np.unique(cells_e, return_index=True, return_counts=True)
        stats["elev_median"][uniq] = _segment_quantile(vals_e, starts, counts, 0.5)
        stats["elev_min"][uniq] = vals_e[starts]
        order = np.lexsort((ls, lc))
        uniq_s, starts_s, counts_s = np.unique(lc[order], return_index=True, return_counts=True)
        stats["slope_p90"][uniq_s] = _segment_quantile(ls[order], starts_s, counts_s, 0.9)
    for k, v in stats.items():
        out[k] = v[ids].astype(np.float32)
    return out


# ---- reading the built file ------------------------------------------------------------------

_lock = threading.Lock()
_cached: tuple[tuple, dict[int, dict]] | None = None


def _signature(path: Path) -> tuple:
    try:
        st = path.stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return (str(path), None)


def load() -> dict[int, dict]:
    """cell_id -> {elev_median, elev_min, slope_p90, water_share, in_city}; empty before the build.
    Loaded on first use and reloaded when the file changes."""
    global _cached
    path = config.backend_data() / TERRAIN_FILE
    sig = _signature(path)
    with _lock:
        if _cached is None or _cached[0] != sig:
            rows: dict[int, dict] = {}
            if path.exists():
                import pyarrow.parquet as pq
                for r in pq.read_table(path).to_pylist():
                    rows[int(r.pop("cell_id"))] = r
            _cached = (sig, rows)
        return _cached[1]


def elevations() -> dict[int, float]:
    """cell_id -> median land elevation in metres (cells with land only)."""
    return {c: r["elev_median"] for c, r in load().items() if r.get("elev_median") is not None}


def water_cells(min_share: float = 0.5) -> set[int]:
    """Cells that are mostly open water."""
    return {c for c, r in load().items() if (r.get("water_share") or 0) >= min_share}
