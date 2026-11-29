"""Build per-cell terrain and per-cell hazard exposure for the hazard outlook.

Steps (free, open data; no API keys):

  1. terrain   Elevation, slope and open water per grid cell from AWS Terrain Tiles (terrarium PNG,
               zoom 13, ~10 m pixels) -> cell_terrain.parquet (app/grid_terrain.py has the columns).
               Tiles are cached in backend_data()/terrain_cache/ (git-ignored with data/). Each cell
               is marked inside or outside the city limits (the union of the Seattle City Council
               districts, City of Seattle open GIS).
  2. exposure  Relative exposure score 0-100 per land cell and hazard (tsunami, flood, earthquake,
               volcano) -> cell_hazard_exposure.parquet. Formula and columns: app/hazard_exposure.py.
               Inputs: the hazard zones and safe places already built by build_hazard_zones.py and
               build_safe_places.py (read through app.geodata), and step 1.

The grid is the app-wide one (app.scoring.riskmodel.GRID: 135 x 80 cells of 0.002 x 0.003 degrees).
Zone shares are measured on a samples x samples point lattice per cell (default 10 x 10, ~22 m apart),
which is plenty for a relative score and avoids clipping thousands of polygons per cell.

Usage, from the repository root:

    CRIMERADAR_DATA_DIR=/path/to/data .venv/bin/python backend/scripts/build_outlook_grid.py
    ... build_outlook_grid.py --skip-terrain     # rescore after rebuilding zones or places

When the terrain fetch fails the previous cell_terrain.parquet is kept (exit code 2); without any
terrain the script stops (exit code 1).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402
import shapely  # noqa: E402
from shapely.geometry import shape  # noqa: E402

from scripts.common import SEATTLE_BBOX, http_client, now_iso, update_sources  # noqa: E402

from app import config, geodata, grid_terrain  # noqa: E402
from app import hazard_exposure as hx  # noqa: E402
from app.geo import SEATTLE_XY  # noqa: E402
from app.scoring.riskmodel import GRID  # noqa: E402

CITY_LIMITS_URL = ("https://services.arcgis.com/ZOyb2t4B0UYuYNYH/arcgis/rest/services/"
                   "Seattle_City_Council_Districts/FeatureServer/0")
CITY_LICENSE = "City of Seattle open GIS data, provided as is without warranty (City of Seattle Open Data Policy)"
ZONE_SEARCH_M = 1500       # nearest zone of the hazard is searched this far from a cell
LEVEL_CODE = {"low": 1, "moderate": 2, "high": 3}
GRID_BBOX = (GRID.lng0, GRID.lat0, GRID.lng0 + GRID.cols * GRID.dlng, GRID.lat0 + GRID.rows * GRID.dlat)

TERRAIN_SCHEMA = pa.schema([
    ("cell_id", pa.int32()), ("elev_median", pa.float32()), ("elev_min", pa.float32()),
    ("slope_p90", pa.float32()), ("water_share", pa.float32()), ("in_city", pa.bool_()),
])
EXPOSURE_SCHEMA = pa.schema([
    ("hazard", pa.string()), ("cell_id", pa.int32()), ("score", pa.int16()), ("level", pa.string()),
    ("zone", pa.float32()), ("elevation_m", pa.float32()), ("in_city", pa.bool_()), ("factors", pa.string()),
])


def write_table(table: pa.Table, path: Path) -> None:
    """Write next to the target and rename, so a running API never reads half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    pq.write_table(table, tmp, compression="zstd")
    os.replace(tmp, path)


def _none(v):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else float(v)


# ---- terrain --------------------------------------------------------------------------------

def fetch_tile(client, z: int, x: int, y: int, cache: Path) -> bytes:
    path = cache / str(z) / str(x) / f"{y}.png"
    if path.exists():
        return path.read_bytes()
    response = client.get(grid_terrain.TILE_URL.format(z=z, x=x, y=y))
    response.raise_for_status()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(response.content)
    return response.content


def terrain_mosaic(client, bbox, z: int, cache: Path) -> tuple[np.ndarray, int, int]:
    """Elevation mosaic (metres) covering the box, with its top-left tile (x0, y0)."""
    from PIL import Image

    x0, y0, x1, y1 = grid_terrain.tile_range(bbox, z)
    rows = []
    for ty in range(y0, y1 + 1):
        row = []
        for tx in range(x0, x1 + 1):
            img = Image.open(io.BytesIO(fetch_tile(client, z, tx, ty, cache))).convert("RGB")
            row.append(grid_terrain.decode_terrarium(np.asarray(img)))
        rows.append(np.hstack(row))
    return np.vstack(rows), x0, y0


def city_limits(client):
    """Seattle city limits (shapely, lon/lat): the union of the city council districts."""
    from scripts.build_hazard_zones import fetch_arcgis

    features = fetch_arcgis(client, CITY_LIMITS_URL, GRID_BBOX, "OBJECTID")
    geoms = [shapely.make_valid(shape(f["geometry"])) for f in features if f.get("geometry")]
    if not geoms:
        raise RuntimeError("no city council districts")
    return shapely.union_all(geoms)


def in_city_flags(cell_ids: np.ndarray, limits) -> list[bool | None]:
    if limits is None:
        return [None] * len(cell_ids)
    centers = np.array([GRID.center(int(c)) for c in cell_ids])
    return [bool(v) for v in shapely.contains_xy(limits, centers[:, 1], centers[:, 0])]


def terrain_table(stats: dict[str, np.ndarray], in_city: list[bool | None]) -> pa.Table:
    return pa.Table.from_pydict({
        "cell_id": stats["cell_id"], "elev_median": stats["elev_median"], "elev_min": stats["elev_min"],
        "slope_p90": stats["slope_p90"], "water_share": stats["water_share"], "in_city": in_city,
    }, schema=TERRAIN_SCHEMA)


def read_terrain(path: Path) -> dict[str, np.ndarray] | None:
    if not path.exists():
        return None
    t = pq.read_table(path).to_pydict()
    return {"cell_id": np.array(t["cell_id"], dtype=np.int32),
            "elev_median": np.array([np.nan if v is None else v for v in t["elev_median"]], dtype=float),
            "slope_p90": np.array([np.nan if v is None else v for v in t["slope_p90"]], dtype=float),
            "water_share": np.array(t["water_share"], dtype=float),
            "in_city": list(t["in_city"])}


# ---- exposure -------------------------------------------------------------------------------

def _to_xy(coords: np.ndarray) -> np.ndarray:
    out = np.empty_like(coords)
    out[:, 0] = (coords[:, 0] - SEATTLE_XY.lng0) * SEATTLE_XY.kx
    out[:, 1] = (coords[:, 1] - SEATTLE_XY.lat0) * SEATTLE_XY.ky
    return out


def zone_shares(cell_ids: np.ndarray, zones: list, samples: int) -> dict[str, tuple[np.ndarray, ...]]:
    """hazard -> (s_high, s_high_or_moderate, s_any) per cell: the largest share of any one source."""
    n, k2 = len(cell_ids), samples * samples
    out = {h: (np.zeros(n), np.zeros(n), np.zeros(n)) for h in hx.SCORED_HAZARDS}
    if not zones or not n:
        return out
    parts, part_zone = [], []
    for zi, z in enumerate(zones):
        for p in shapely.get_parts(z.geometry):
            parts.append(p)
            part_zone.append(zi)
    tree = shapely.STRtree(parts)
    part_zone = np.array(part_zone)
    zone_kind = np.array([z.kind for z in zones], dtype=object)
    zone_source = np.array([z.source for z in zones], dtype=object)
    zone_level = np.array([LEVEL_CODE.get(z.level, 1) for z in zones], dtype=np.int8)

    rows, cols = np.divmod(cell_ids.astype(np.int64), 100)
    offs = (np.arange(samples) + 0.5) / samples
    oy, ox = (a.ravel() for a in np.meshgrid(offs, offs, indexing="ij"))
    hit_pt, hit_zone = [], []
    chunk = max(1, 200_000 // k2)
    for s in range(0, n, chunk):
        lat = GRID.lat0 + (rows[s:s + chunk, None] + oy[None, :]) * GRID.dlat
        lng = GRID.lng0 + (cols[s:s + chunk, None] + ox[None, :]) * GRID.dlng
        hits = tree.query(shapely.points(lng.ravel(), lat.ravel()), predicate="intersects")
        hit_pt.append(hits[0] + s * k2)
        hit_zone.append(part_zone[hits[1]])
    pt, zi = np.concatenate(hit_pt), np.concatenate(hit_zone)

    for hazard in hx.SCORED_HAZARDS:
        mask = np.isin(zone_kind[zi], geodata.HAZARD_ZONE_KINDS.get(hazard, ()))
        s_high, s_hm, s_all = out[hazard]
        for source in sorted(set(zone_source[zi[mask]])):
            m = mask & (zone_source[zi] == source)
            level = np.zeros(n * k2, dtype=np.int8)
            np.maximum.at(level, pt[m], zone_level[zi[m]])
            level = level.reshape(n, k2)
            np.maximum(s_high, (level >= 3).mean(axis=1), out=s_high)
            np.maximum(s_hm, (level >= 2).mean(axis=1), out=s_hm)
            np.maximum(s_all, (level >= 1).mean(axis=1), out=s_all)
    return out


def cell_boxes_xy(cell_ids: np.ndarray):
    rows, cols = np.divmod(cell_ids.astype(np.int64), 100)
    s = GRID.lat0 + rows * GRID.dlat
    w = GRID.lng0 + cols * GRID.dlng
    x0 = (w - SEATTLE_XY.lng0) * SEATTLE_XY.kx
    y0 = (s - SEATTLE_XY.lat0) * SEATTLE_XY.ky
    return shapely.box(x0, y0, x0 + GRID.dlng * SEATTLE_XY.kx, y0 + GRID.dlat * SEATTLE_XY.ky)


def zone_distances(cell_ids: np.ndarray, zones: list, hazard: str, covered: np.ndarray) -> list[float | None]:
    """Metres from each cell to the nearest zone of the hazard (0 when covered, None beyond ZONE_SEARCH_M)."""
    kinds = set(geodata.HAZARD_ZONE_KINDS.get(hazard, ()))
    parts = [p for z in zones if z.kind in kinds for p in shapely.get_parts(z.geometry)]
    out: list[float | None] = [0.0 if c else None for c in covered]
    need = np.nonzero(~covered)[0]
    if not parts or not need.size:
        return out
    tree = shapely.STRtree(shapely.transform(np.array(parts, dtype=object), _to_xy))
    idx, dist = tree.query_nearest(cell_boxes_xy(cell_ids[need]), max_distance=ZONE_SEARCH_M,
                                   return_distance=True)
    for i, d in zip(idx[0], dist):
        j = int(need[i])
        out[j] = float(d) if out[j] is None else min(out[j], float(d))
    return out


def place_distances(cell_ids: np.ndarray, places: list) -> list[float | None]:
    """Metres from each cell centre to the nearest of the places (None when there are none)."""
    if not places:
        return [None] * len(cell_ids)
    centers = np.array([SEATTLE_XY.to_xy(*GRID.center(int(c))) for c in cell_ids])
    pxy = np.array([SEATTLE_XY.to_xy(p.lat, p.lng) for p in places])
    best = np.full(len(cell_ids), np.inf)
    for s in range(0, len(pxy), 256):
        d = np.hypot(centers[:, None, 0] - pxy[None, s:s + 256, 0], centers[:, None, 1] - pxy[None, s:s + 256, 1])
        np.minimum(best, d.min(axis=1), out=best)
    return [float(v) for v in best]


def exposure_rows(terrain: dict, zones: list, places_by_hazard: dict[str, list], samples: int = 10) -> list[dict]:
    """Score every land cell for every scored hazard -> rows of cell_hazard_exposure.parquet."""
    land = np.nonzero(np.asarray(terrain["water_share"]) <= hx.LAND_WATER_SHARE)[0]
    cell_ids = np.asarray(terrain["cell_id"])[land]
    elev = [_none(terrain["elev_median"][i]) for i in land]
    slope = [_none(terrain["slope_p90"][i]) for i in land]
    in_city = [terrain["in_city"][i] for i in land]
    shares = zone_shares(cell_ids, zones, samples)
    rows = []
    for hazard in hx.SCORED_HAZARDS:
        s_high, s_hm, s_all = shares[hazard]
        zone_d = zone_distances(cell_ids, zones, hazard, s_all > 0)
        place_d = place_distances(cell_ids, places_by_hazard.get(hazard, []))
        for j, cell in enumerate(cell_ids):
            e = hx.exposure(hazard, float(s_high[j]), float(s_hm[j]), float(s_all[j]), elev[j], slope[j],
                            zone_d[j], place_d[j])
            factors = {**e["factors"], "inCity": in_city[j]}
            rows.append({"hazard": hazard, "cell_id": int(cell), "score": e["score"], "level": e["level"],
                         "zone": factors["zone"], "elevation_m": elev[j], "in_city": in_city[j],
                         "factors": json.dumps(factors, separators=(",", ":"))})
    return rows


def write_exposure(rows: list[dict], directory: Path) -> Path:
    path = directory / hx.EXPOSURE_FILE
    write_table(pa.Table.from_pylist(rows, schema=EXPOSURE_SCHEMA), path)
    return path


def level_counts(rows: list[dict]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        c = out.setdefault(r["hazard"], {"high": 0, "moderate": 0, "low": 0})
        c[r["level"]] += 1
    return out


# ---- main -----------------------------------------------------------------------------------

def build_terrain(out: Path, zoom: int) -> tuple[dict | None, list[dict], bool]:
    """-> (terrain arrays or None, sources entries, failed)."""
    path = out / grid_terrain.TERRAIN_FILE
    previous = read_terrain(path)
    terrain_entry = {"key": "aws-terrain-tiles", "name": "AWS Terrain Tiles (Mapzen terrarium elevation)",
                     "category": "terrain", "url": "https://registry.opendata.aws/terrain-tiles/",
                     "license": grid_terrain.TERRAIN_LICENSE, "attribution": grid_terrain.TERRAIN_ATTRIBUTION}
    city_entry = {"key": "seattle-city-limits", "name": "Seattle city limits (City Council districts)",
                  "category": "terrain", "url": CITY_LIMITS_URL, "license": CITY_LICENSE,
                  "attribution": "City of Seattle Open Data"}
    entries, failed = [], False
    with http_client(120) as client:
        t0 = time.time()
        try:
            elev, x0, y0 = terrain_mosaic(client, GRID_BBOX, zoom, out / "terrain_cache")
            stats = grid_terrain.cell_terrain(elev, x0, y0, zoom)
            del elev
            entries.append({**terrain_entry, "status": "ok", "count": len(stats["cell_id"]), "fetchedAt": now_iso()})
            print(f"  terrain: {len(stats['cell_id'])} cells ({time.time() - t0:.0f} s)")
        except Exception as exc:  # noqa: BLE001 - keep the previous terrain
            failed = True
            print(f"  terrain: FAILED, keeping the previous file: {exc}", file=sys.stderr)
            entries.append({**terrain_entry, "status": "error"})
            return previous, entries, failed
        try:
            limits = city_limits(client)
            in_city = in_city_flags(stats["cell_id"], limits)
            entries.append({**city_entry, "status": "ok", "count": sum(1 for v in in_city if v),
                            "fetchedAt": now_iso()})
            print(f"  city limits: {sum(1 for v in in_city if v)} cells inside the city")
        except Exception as exc:  # noqa: BLE001 - fall back to the previous flags
            failed = True
            print(f"  city limits: FAILED, keeping the previous flags: {exc}", file=sys.stderr)
            old = dict(zip(previous["cell_id"].tolist(), previous["in_city"])) if previous else {}
            in_city = [old.get(int(c)) for c in stats["cell_id"]]
            entries.append({**city_entry, "status": "error"})
    write_table(terrain_table(stats, in_city), path)
    return read_terrain(path), entries, failed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-terrain", action="store_true", help="reuse cell_terrain.parquet; only rescore")
    ap.add_argument("--zoom", type=int, default=grid_terrain.ZOOM, help="terrain tile zoom (default 13)")
    ap.add_argument("--samples", type=int, default=10, help="zone sample points per cell side (default 10)")
    args = ap.parse_args(argv)

    out = config.backend_data()
    started = time.time()
    failed = False
    entries: list[dict] = []
    if args.skip_terrain:
        terrain = read_terrain(out / grid_terrain.TERRAIN_FILE)
    else:
        print("Terrain:")
        terrain, entries, failed = build_terrain(out, args.zoom)
    if terrain is None:
        print("no terrain: run without --skip-terrain (needs the network)", file=sys.stderr)
        return 1

    geodata.reload()
    avail = geodata.available()
    if not avail["zones"] or not avail["places"]:
        print(f"warning: built geodata {avail}; exposure needs build_hazard_zones.py and build_safe_places.py",
              file=sys.stderr)
    print("Exposure:")
    t0 = time.time()
    zones = geodata.zones_in_bbox(GRID_BBOX)
    places = {h: geodata.all_places(geodata.HAZARD_PLACE_KINDS[h]) for h in hx.SCORED_HAZARDS}
    rows = exposure_rows(terrain, zones, places, args.samples)
    write_exposure(rows, out)
    for hazard, counts in level_counts(rows).items():
        print(f"  {hazard}: {sum(counts.values())} cells {counts}")
    print(f"  exposure: {len(rows)} rows from {len(zones)} zones ({time.time() - t0:.0f} s)")
    if entries:
        update_sources(entries, out)
    print(f"written to {out} in {time.time() - started:.1f} s")
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
