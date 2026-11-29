"""Ground elevation for every grid cell (app.scoring.riskmodel.GRID), for the flood and tsunami models.

Source: AWS Terrain Tiles (Mapzen terrarium PNGs, Open Data on AWS, free, no key) at zoom 12, about
26 m per pixel. Each cell (about 220 m x 225 m) is sampled at 9 points; its elevation is the median.
A cell is open water when its median is below 1.5 m (Puget Sound reads about 0 m; the lowest Seattle
land, SODO and Georgetown, is about 5 m) or its samples are perfectly flat and low (lakes are
hydro-flattened in the source data).

First that works:
1. the in-memory copy;
2. a JSON cache in config.backend_data() (`simulator_terrain_z12.json`, git-ignored) from an earlier fetch;
3. a fetch of about 24 tiles, then written to the cache. Never in offline mode (tests), and at most
   once every RETRY_AFTER_S after a failure.
Without any of them the flood and tsunami models fall back to radius rings.

Prefetch once (needs the network): `PYTHONPATH=backend .venv/bin/python -m app.simulation.terrain`.

Terrarium decoding: elevation_m = R * 256 + G + B / 256 - 32768.
Attribution: "Terrain: Mapzen / AWS Terrain Tiles (Open Data on AWS)". This module is the simulator's
own; it does not depend on any other terrain build.
"""

from __future__ import annotations

import io
import json
import logging
import math
import statistics
import struct
import threading
import time
import zlib

import httpx

from .. import config
from ..scoring.riskmodel import GRID

log = logging.getLogger(__name__)

TILE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
ZOOM = 12
CACHE_NAME = f"simulator_terrain_z{ZOOM}.json"
RETRY_AFTER_S = 300
SAMPLE_OFFSETS = (-1 / 3, 0.0, 1 / 3)       # 3 x 3 samples per cell, as fractions of the cell size
FLAT_WATER_RANGE_M = 0.05                    # hydro-flattened lake surface
FLAT_WATER_MAX_M = 15.0
SEA_BELOW_M = 1.5                            # Puget Sound reads about 0 m (no bathymetry)
ATTRIBUTION = "Terrain: Mapzen / AWS Terrain Tiles (Open Data on AWS)"

_lock = threading.Lock()
_terrain: tuple[dict[int, float], set[int]] | None = None
_failed_at = 0.0


# ---- grid ----

def cell_center(cell_id: int) -> tuple[float, float]:
    """cell_id -> (lat, lng) of its centre."""
    return GRID.center(cell_id)


def cell_at(lat: float, lng: float) -> int | None:
    cell = GRID.cell(lat, lng)
    return None if cell < 0 else cell


def all_cells() -> list[int]:
    return [r * 100 + c for r in range(GRID.rows) for c in range(GRID.cols)]


# ---- PNG decoding (8-bit RGB/RGBA, non-interlaced; no image library needed) ----

def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def decode_png(data: bytes) -> tuple[int, int, int, list[bytearray]]:
    """-> (width, height, bytes per pixel, rows of raw pixel bytes)."""
    try:  # Pillow is much faster when it happens to be installed
        from PIL import Image  # type: ignore[import-not-found]

        img = Image.open(io.BytesIO(data)).convert("RGB")
        w, h = img.size
        raw = img.tobytes()
        return w, h, 3, [bytearray(raw[r * w * 3:(r + 1) * w * 3]) for r in range(h)]
    except ImportError:
        pass
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, width = 8, b"", 0
    height = bpp = 0
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", chunk)
            if depth != 8 or color not in (2, 6) or interlace:
                raise ValueError("unsupported PNG format")
            bpp = 3 if color == 2 else 4
        elif kind == b"IDAT":
            idat += chunk
        elif kind == b"IEND":
            break
        pos += 12 + length
    raw = zlib.decompress(idat)
    stride = width * bpp
    rows: list[bytearray] = []
    prev = bytearray(stride)
    i = 0
    for _ in range(height):
        ftype = raw[i]
        line = bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        if ftype == 1:
            for x in range(bpp, stride):
                line[x] = (line[x] + line[x - bpp]) & 0xFF
        elif ftype == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 0xFF
        elif ftype == 3:
            for x in range(stride):
                left = line[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + ((left + prev[x]) >> 1)) & 0xFF
        elif ftype == 4:
            for x in range(stride):
                left = line[x - bpp] if x >= bpp else 0
                up_left = prev[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + _paeth(left, prev[x], up_left)) & 0xFF
        rows.append(line)
        prev = line
    return width, height, bpp, rows


# ---- tiles ----

def tile_xy(lat: float, lng: float, z: int) -> tuple[float, float]:
    n = 2 ** z
    x = (lng + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def fetch_tile(z: int, x: int, y: int) -> bytes:
    r = httpx.get(TILE_URL.format(z=z, x=x, y=y), timeout=15, headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    return r.content


def fetch_terrain() -> tuple[dict[int, float], set[int]]:
    """Sample every cell from the terrarium tiles -> (elevation per cell, open-water cells)."""
    tiles: dict[tuple[int, int], tuple[int, int, int, list[bytearray]]] = {}
    elevations: dict[int, float] = {}
    water: set[int] = set()
    for cell in all_cells():
        lat, lng = cell_center(cell)
        samples = []
        for dy in SAMPLE_OFFSETS:
            for dx in SAMPLE_OFFSETS:
                fx, fy = tile_xy(lat + dy * GRID.dlat, lng + dx * GRID.dlng, ZOOM)
                key = (int(fx), int(fy))
                if key not in tiles:
                    tiles[key] = decode_png(fetch_tile(ZOOM, *key))
                w, h, bpp, rows = tiles[key]
                px = min(w - 1, int((fx - key[0]) * w))
                py = min(h - 1, int((fy - key[1]) * h))
                r, g, b = rows[py][px * bpp:px * bpp + 3]
                samples.append(r * 256 + g + b / 256 - 32768)
        median = statistics.median(samples)
        elevations[cell] = round(median, 1)
        flat = max(samples) - min(samples) <= FLAT_WATER_RANGE_M
        if median < SEA_BELOW_M or (flat and median <= FLAT_WATER_MAX_M):
            water.add(cell)
    return elevations, water


def _cache_path():
    return config.backend_data() / CACHE_NAME


def _load_cache() -> tuple[dict[int, float], set[int]] | None:
    path = _cache_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        return {int(k): float(v) for k, v in data["elevations"].items()}, {int(c) for c in data.get("water", [])}
    except (ValueError, KeyError, OSError):
        return None


def _save_cache(elevations: dict[int, float], water: set[int]) -> None:
    try:
        path = _cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"source": TILE_URL, "zoom": ZOOM, "attribution": ATTRIBUTION,
                                    "elevations": elevations, "water": sorted(water)}, separators=(",", ":")))
    except OSError:
        log.info("could not write the terrain cache")


def _from_grid_build() -> tuple[dict[int, float], set[int]] | None:
    """Per-cell terrain from scripts/build_outlook_grid.py (cell_terrain.parquet), when it was built:
    the same grid, so no tile download at request time (this is what a fresh server uses)."""
    from .. import grid_terrain
    try:
        elevations = grid_terrain.elevations()
    except Exception:  # noqa: BLE001 - a broken file must not break the simulator
        log.info("could not read the built terrain grid")
        return None
    return (elevations, grid_terrain.water_cells()) if elevations else None


def terrain(fetch: bool = True) -> tuple[dict[int, float], set[int]] | None:
    """(elevation in m above sea level per cell id, open-water cells), or None when unavailable."""
    global _terrain, _failed_at
    with _lock:
        if _terrain is not None:
            return _terrain
        cached = _load_cache() or _from_grid_build()
        if cached:
            _terrain = cached
            return _terrain
        if not fetch or config.offline() or (_failed_at and time.monotonic() - _failed_at < RETRY_AFTER_S):
            return None
        try:
            elevations, water = fetch_terrain()
        except Exception as exc:  # network or decoding: degrade to the radius-only models
            _failed_at = time.monotonic()
            log.warning("terrain tiles unavailable (%s); flood and tsunami use the radius model", type(exc).__name__)
            return None
        _save_cache(elevations, water)
        _terrain = (elevations, water)
        return _terrain


def cell_elevations() -> dict[int, float] | None:
    """Elevation (m above sea level) per cell id, or None when no source is available."""
    t = terrain()
    return t[0] if t else None


def water_cells() -> set[int]:
    """Cells that are mostly open water (sea or lake); empty without terrain."""
    t = terrain()
    return set(t[1]) if t else set()


def reset() -> None:
    """Forget the in-memory copy and any failure (tests)."""
    global _terrain, _failed_at
    with _lock:
        _terrain, _failed_at = None, 0.0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    started = time.monotonic()
    result = terrain()
    if result is None:
        raise SystemExit("terrain tiles could not be fetched (offline mode or no network)")
    elev, water_set = result
    print(f"{len(elev)} cells, {len(water_set)} water, {time.monotonic() - started:.1f} s -> {_cache_path()}")
