"""Shared helpers for the backend build scripts: HTTP, Parquet writers and the sources file.

The writers are the only code that creates the files `app.geodata` reads, so the file contract in
`app/geodata.py` and the columns here must change together.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402
import shapely  # noqa: E402

from app import config, geodata  # noqa: E402

# Seattle box as (west, south, east, north), a little wider than the city limits (app.geo.SEATTLE).
SEATTLE_BBOX = (-122.46, 47.48, -122.22, 47.75)


def stable_id(source: str, ref: str) -> int:
    """A 48-bit id from (source, ref): the same across rebuilds and exact in JavaScript numbers."""
    return int.from_bytes(hashlib.blake2b(f"{source}:{ref}".encode(), digest_size=6).digest(), "big")


# ---- HTTP -----------------------------------------------------------------------------------

def http_client(timeout: float = 120):
    import httpx

    return httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": config.USER_AGENT})


def get_json(client, url: str, params: dict | None = None, tries: int = 3):
    """GET a JSON document, retrying twice with a short pause."""
    for attempt in range(tries):
        try:
            response = client.get(url, params=params)
            response.raise_for_status()
            return response.json()
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(3 * (attempt + 1))
    raise AssertionError("unreachable")


# ---- writers --------------------------------------------------------------------------------

def _write(table: pa.Table, path: Path) -> None:
    """Write next to the target and rename, so a running API never reads half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    pq.write_table(table, tmp, compression="zstd")
    os.replace(tmp, path)


def _geo_metadata(types: list[str]) -> dict:
    # GeoParquet 1.0: no "crs" key means OGC:CRS84 (WGS84 longitude, latitude).
    return {b"geo": json.dumps({"version": "1.0.0", "primary_column": "geometry", "columns": {
        "geometry": {"encoding": "WKB", "geometry_types": types}}}).encode()}


PLACE_SCHEMA = pa.schema([
    ("place_id", pa.int64()), ("source", pa.string()), ("source_ref", pa.string()), ("kind", pa.string()),
    ("name", pa.string()), ("address", pa.string()), ("phone", pa.string()), ("opening_hours", pa.string()),
    ("capacity", pa.int32()), ("wheelchair", pa.string()), ("tags", pa.string()),
    ("lat", pa.float64()), ("lng", pa.float64()),
])

PARKING_SCHEMA = pa.schema([
    ("parking_id", pa.int64()), ("osm_ref", pa.string()), ("name", pa.string()), ("parking", pa.string()),
    ("capacity", pa.int32()), ("fee", pa.string()), ("access", pa.string()),
    ("lat", pa.float64()), ("lng", pa.float64()),
])

ZONE_SCHEMA = pa.schema([
    ("zone_id", pa.int64()), ("hazard", pa.string()), ("kind", pa.string()), ("source", pa.string()),
    ("source_ref", pa.string()), ("name", pa.string()), ("level", pa.string()), ("properties", pa.string()),
    ("license", pa.string()), ("geometry", pa.binary()),
])

FOOTPRINT_SCHEMA = pa.schema([("kind", pa.string()), ("geometry", pa.binary())])


def write_places(rows: list[dict], directory: Path | None = None) -> Path:
    """rows: dicts with source, source_ref, kind, name, lat, lng and optional address, phone,
    opening_hours, capacity, wheelchair, tags (dict). Duplicate (source, source_ref): the last wins."""
    unique = {(r["source"], r["source_ref"]): r for r in rows}
    out = sorted(unique.values(), key=lambda r: (r["source"], r["source_ref"]))
    table = pa.Table.from_pylist([{
        "place_id": stable_id(r["source"], r["source_ref"]), "source": r["source"], "source_ref": r["source_ref"],
        "kind": r["kind"], "name": r["name"], "address": r.get("address"), "phone": r.get("phone"),
        "opening_hours": r.get("opening_hours"), "capacity": r.get("capacity"), "wheelchair": r.get("wheelchair"),
        "tags": json.dumps(r.get("tags") or {}, ensure_ascii=False, sort_keys=True),
        "lat": float(r["lat"]), "lng": float(r["lng"]),
    } for r in out], schema=PLACE_SCHEMA)
    path = (directory or config.backend_data()) / geodata.PLACES_FILE
    _write(table, path)
    return path


def write_parking(rows: list[dict], directory: Path | None = None) -> Path:
    """rows: dicts with osm_ref, lat, lng and optional name, parking, capacity, fee, access."""
    unique = {r["osm_ref"]: r for r in rows}
    table = pa.Table.from_pylist([{
        "parking_id": stable_id("osm", r["osm_ref"]), "osm_ref": r["osm_ref"], "name": r.get("name"),
        "parking": r.get("parking"), "capacity": r.get("capacity"), "fee": r.get("fee"), "access": r.get("access"),
        "lat": float(r["lat"]), "lng": float(r["lng"]),
    } for _, r in sorted(unique.items())], schema=PARKING_SCHEMA)
    path = (directory or config.backend_data()) / geodata.PARKING_FILE
    _write(table, path)
    return path


def write_zones(rows: list[dict], directory: Path | None = None) -> Path:
    """rows: dicts with hazard, kind, source, source_ref, name, level, license, geometry (shapely
    (Multi)Polygon in lon/lat) and optional properties (dict)."""
    unique = {(r["source"], r["source_ref"]): r for r in rows}
    out = sorted(unique.values(), key=lambda r: (r["source"], r["source_ref"]))
    table = pa.Table.from_pylist([{
        "zone_id": stable_id(r["source"], r["source_ref"]), "hazard": r["hazard"], "kind": r["kind"],
        "source": r["source"], "source_ref": r["source_ref"], "name": r["name"], "level": r["level"],
        "properties": json.dumps(r.get("properties") or {}, ensure_ascii=False, sort_keys=True),
        "license": r["license"], "geometry": shapely.to_wkb(as_multipolygon(r["geometry"])),
    } for r in out], schema=ZONE_SCHEMA)
    table = table.replace_schema_metadata(_geo_metadata(["MultiPolygon"]))
    path = (directory or config.backend_data()) / geodata.ZONES_FILE
    _write(table, path)
    return path


def write_footprints(footprints: dict[str, object], directory: Path | None = None) -> Path:
    """footprints: zone kind -> shapely (Multi)Polygon in lon/lat."""
    table = pa.Table.from_pylist([{"kind": k, "geometry": shapely.to_wkb(as_multipolygon(g))}
                                  for k, g in sorted(footprints.items())], schema=FOOTPRINT_SCHEMA)
    table = table.replace_schema_metadata(_geo_metadata(["MultiPolygon"]))
    path = (directory or config.backend_data()) / geodata.FOOTPRINTS_FILE
    _write(table, path)
    return path


def as_multipolygon(geom):
    """Polygons of any geometry as one MultiPolygon (empty when there are none)."""
    parts = [g for g in shapely.get_parts(geom) if g.geom_type in ("Polygon", "MultiPolygon")]
    polys = [p for g in parts for p in shapely.get_parts(g) if not p.is_empty]
    return shapely.MultiPolygon(polys)


# ---- sources file ---------------------------------------------------------------------------

def update_sources(entries: list[dict], directory: Path | None = None) -> Path:
    """Merge entries (key, name, category, url, license, attribution, status, count, fetchedAt) into
    sources.json; entries of other scripts are kept."""
    path = (directory or config.backend_data()) / geodata.SOURCES_FILE
    current = {}
    if path.exists():
        current = {s["key"]: s for s in json.loads(path.read_text()).get("sources", [])}
    for entry in entries:
        previous = current.get(entry["key"], {})
        merged = {**previous, **entry}
        if entry.get("status") != "ok":  # keep the last good fetch time and count
            merged["fetchedAt"] = previous.get("fetchedAt")
            merged["count"] = previous.get("count", entry.get("count"))
        current[entry["key"]] = merged
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"sources": sorted(current.values(), key=lambda s: (s["category"], s["key"]))},
                              indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, path)
    return path


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def count_by(rows: list[dict], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        counts[str(row.get(key))] = counts.get(str(row.get(key)), 0) + 1
    return dict(sorted(counts.items()))
