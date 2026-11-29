"""Build the official hazard-zone files for survival mode.

Sources (free and open data, no API keys), clipped to the Seattle box:

  * Tsunami inundation: Washington Geological Survey (WA DNR) models for an M7.5 Seattle Fault and
    an M9 Cascadia (L1) earthquake, as published by the City of Seattle.
  * Liquefaction-prone areas, known landslides, potential landslide areas, steep slopes (40 % or
    more) and flood-prone areas: City of Seattle Environmentally Critical Areas (ECA).
  * FEMA National Flood Hazard Layer: 1 % (100-year) and 0.2 % (500-year) annual-chance flood zones.
  * USGS Mount Rainier lahar and post-lahar sediment zones, as published by the City of Seattle.

Writes hazard_zones.parquet (one row per zone polygon, simplified ~2 m), hazard_zone_footprints.parquet
(one dissolved outline per zone kind, ~10 m) and the zone entries of sources.json to
config.backend_data(). When a source fails, its zones from the previous build are kept.

Usage, from the repository root:

    CRIMERADAR_DATA_DIR=/path/to/data .venv/bin/python backend/scripts/build_hazard_zones.py
    ... build_hazard_zones.py --only fema-nfhl,usgs-volcano-zones
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import shapely  # noqa: E402
from shapely.geometry import box, shape  # noqa: E402

from scripts.common import (SEATTLE_BBOX, as_multipolygon, count_by, get_json, http_client, now_iso,  # noqa: E402
                            update_sources, write_footprints, write_zones)

from app import config, geodata  # noqa: E402

SEATTLE_GIS = "https://services.arcgis.com/ZOyb2t4B0UYuYNYH/arcgis/rest/services"
FEMA_NFHL = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28"
CLIP_MARGIN = 0.01        # degrees kept around the box
SIMPLIFY_DEG = 0.00002    # ~2 m: zone outlines are stored simplified
DISSOLVE_TILE_DEG = 0.01  # steep-slope patches are merged per ~1 km tile and level
FOOTPRINT_SIMPLIFY_DEG = 0.0001  # ~10 m
FOOTPRINT_GRID_DEG = 0.00001

SEATTLE_LICENSE = "City of Seattle open GIS data, provided as is without warranty (City of Seattle Open Data Policy)"
DNR_LICENSE = ("Washington Geological Survey (WA DNR) tsunami model, vectorised and published by the City of "
               "Seattle; public data, provided as is")
FEMA_LICENSE = "FEMA National Flood Hazard Layer, US federal government data (public domain)"
USGS_VOLCANO_LICENSE = ("USGS volcano hazard zones compiled by the Washington Geological Survey, published by "
                        "the City of Seattle; US public domain / public data, provided as is")
ATTRIBUTION = {
    SEATTLE_LICENSE: "City of Seattle Open Data",
    DNR_LICENSE: "Washington Geological Survey (WA DNR), via City of Seattle Open Data",
    FEMA_LICENSE: "FEMA National Flood Hazard Layer",
    USGS_VOLCANO_LICENSE: "USGS and Washington Geological Survey, via City of Seattle Open Data",
}


def tsunami_level(value) -> str:
    return {3: "high", 2: "moderate", 1: "low"}.get(int(value or 0), "low")


TSUNAMI_DEPTH = {3: "deeper than 6 ft", 2: "1 to 6 ft deep", 1: "up to 1 ft deep"}


def _tsunami(field: str, scenario: str):
    def rule(props: dict):
        value = int(props.get(field) or 0)
        name = f"Tsunami inundation, {scenario}: water {TSUNAMI_DEPTH.get(value, 'depth unknown')}"
        return tsunami_level(value), name, {"depthClass": value, "scenario": scenario}
    return rule


def fema_rule(props: dict):
    """FEMA flood zones: A*/V* = 1 % annual chance (100-year, high); X shaded = 0.2 % (500-year, moderate);
    levee-protected X = low; unshaded X (minimal hazard), D and open water are skipped."""
    zone = (props.get("FLD_ZONE") or "").strip().upper()
    subtype = (props.get("ZONE_SUBTY") or "").strip().upper()
    extra = {"fldZone": zone, "zoneSubtype": subtype or None, "sfha": props.get("SFHA_TF"),
             "staticBfe": props.get("STATIC_BFE") if (props.get("STATIC_BFE") or -9999) > -9999 else None}
    if zone.startswith("V"):
        return "high", f"FEMA coastal flood zone {zone} (1% annual chance, wave action)", extra
    if zone.startswith("A"):
        return "high", f"FEMA flood zone {zone} (1% annual chance, the '100-year' flood)", extra
    if zone == "X" and "0.2 PCT" in subtype:
        return "moderate", "FEMA flood zone X shaded (0.2% annual chance, the '500-year' flood)", extra
    if zone == "X" and "LEVEE" in subtype:
        return "low", "FEMA flood zone X: reduced flood risk due to levee", extra
    return None


def volcano_rule(props: dict):
    kind = (props.get("HAZARD_TYPE") or "").strip()
    volcano = props.get("VOLCANO") or "volcano"
    extra = {"volcano": volcano, "hazardType": kind, "link": props.get("HYPERLINK")}
    if kind == "Lahars":
        return "high", f"{volcano} lahar hazard zone", extra
    if kind == "Sediment":
        return "moderate", f"{volcano} post-lahar sedimentation zone (river flooding from lahar sediment)", extra
    return None


def known_slide_rule(props: dict):
    year = props.get("YEAR_")
    return "high", f"Known landslide{f' ({year})' if year else ''}", {"year": year}


# key, name, hazard, kind, url, out fields, rule(props) -> (level, name, extra) | None, license, dissolve
ZONE_SOURCES = [
    {"key": "seattle-tsunami-seattle-fault", "name": "Seattle Fault tsunami model 2022 (WA DNR)",
     "hazard": "tsunami", "kind": "tsunami_inundation",
     "url": f"{SEATTLE_GIS}/Seattle_Fault_Tsunami_Model_2022/FeatureServer/1", "fields": "OBJECTID,FieldDissolve",
     "rule": _tsunami("FieldDissolve", "M7.5 Seattle Fault earthquake (WA DNR 2022)"), "license": DNR_LICENSE},
    {"key": "seattle-tsunami-cascadia", "name": "Cascadia L1 tsunami inundation (WA DNR)",
     "hazard": "tsunami", "kind": "tsunami_inundation",
     "url": f"{SEATTLE_GIS}/Cascadia_L1_Tsunami_Inundation/FeatureServer/5", "fields": "OBJECTID,SimplifedInundation",
     "rule": _tsunami("SimplifedInundation", "M9 Cascadia subduction zone earthquake (WA DNR, L1 scenario)"),
     "license": DNR_LICENSE},
    {"key": "seattle-eca-liquefaction", "name": "Seattle ECA liquefaction-prone areas",
     "hazard": "earthquake", "kind": "liquefaction",
     "url": f"{SEATTLE_GIS}/ECA_Liquefaction_Prone_Areas/FeatureServer/5", "fields": "OBJECTID",
     "rule": lambda p: ("high", "Liquefaction-prone area (ground can turn soft in strong shaking)", {}),
     "license": SEATTLE_LICENSE},
    {"key": "seattle-eca-known-slides", "name": "Seattle ECA known landslides",
     "hazard": "flood", "kind": "landslide",
     "url": f"{SEATTLE_GIS}/Environmentally_Critical_Areas_Known_Slides/FeatureServer/1", "fields": "OBJECTID,YEAR_",
     "rule": known_slide_rule, "license": SEATTLE_LICENSE},
    {"key": "seattle-eca-potential-slides", "name": "Seattle ECA potential landslide areas",
     "hazard": "flood", "kind": "landslide",
     "url": f"{SEATTLE_GIS}/Environmentally_Critical_Areas_Potential_Slide_Areas/FeatureServer/7", "fields": "OBJECTID",
     "rule": lambda p: ("moderate", "Potential landslide area (geology prone to sliding when wet or shaken)", {}),
     "license": SEATTLE_LICENSE},
    {"key": "seattle-eca-steep-slopes", "name": "Seattle ECA steep slopes (40 % or more)",
     "hazard": "flood", "kind": "landslide",
     "url": f"{SEATTLE_GIS}/Environmentally_Critical_Areas_Steep_Slope/FeatureServer/9", "fields": "OBJECTID",
     "rule": lambda p: ("moderate", "Steep slope, 40% grade or more", {}), "license": SEATTLE_LICENSE,
     "dissolve": True},
    {"key": "seattle-eca-flood-prone", "name": "Seattle ECA flood-prone areas",
     "hazard": "flood", "kind": "flood_zone",
     "url": f"{SEATTLE_GIS}/ECA_Flood_Prone_Areas/FeatureServer/0", "fields": "OBJECTID",
     "rule": lambda p: ("moderate", "Flood-prone area (FEMA flood zone plus 100 ft buffer)", {}),
     "license": SEATTLE_LICENSE},
    {"key": "fema-nfhl", "name": "FEMA National Flood Hazard Layer, flood hazard zones",
     "hazard": "flood", "kind": "flood_zone",
     "url": FEMA_NFHL, "fields": "OBJECTID,FLD_AR_ID,FLD_ZONE,ZONE_SUBTY,SFHA_TF,STATIC_BFE",
     "where": ("FLD_ZONE <> 'OPEN WATER' AND NOT (FLD_ZONE = 'X' AND "
               "(ZONE_SUBTY IS NULL OR ZONE_SUBTY LIKE 'AREA OF MINIMAL%'))"),
     "rule": fema_rule, "license": FEMA_LICENSE, "page": 200},
    {"key": "usgs-volcano-zones", "name": "USGS volcano hazard zones (Mount Rainier lahars and sediment)",
     "hazard": "volcano", "kind": "lahar",
     "url": f"{SEATTLE_GIS}/Volcanic_Hazards_from_USGS/FeatureServer/9",
     "fields": "OBJECTID,VOLCANO,HAZARD_TYPE,HYPERLINK",
     "rule": volcano_rule, "license": USGS_VOLCANO_LICENSE},
]


# ---- fetch and shape ----------------------------------------------------------------------

def fetch_arcgis(client, url: str, bbox, fields: str, where: str = "1=1", page: int = 1000) -> list[dict]:
    """All features of an ArcGIS layer that touch the box, as GeoJSON in EPSG:4326."""
    west, south, east, north = bbox
    features, offset = [], 0
    while True:
        params = {
            "where": where, "outFields": fields, "returnGeometry": "true", "outSR": 4326, "f": "geojson",
            "geometry": f"{west},{south},{east},{north}", "geometryType": "esriGeometryEnvelope", "inSR": 4326,
            "spatialRel": "esriSpatialRelIntersects", "geometryPrecision": 6,
            "resultOffset": offset, "resultRecordCount": page, "orderByFields": "OBJECTID",
        }
        body = get_json(client, f"{url}/query", params)
        if "error" in body:
            raise RuntimeError(f"{url}: {body['error']}")
        batch = body.get("features", [])
        features.extend(batch)
        more = body.get("exceededTransferLimit") or body.get("properties", {}).get("exceededTransferLimit")
        if not batch or not more:
            return features
        offset += len(batch)


def clip_geometry(geojson: dict, clip):
    """GeoJSON geometry -> valid, simplified MultiPolygon inside the clip box (None when empty)."""
    geom = shapely.make_valid(shape(geojson))
    geom = shapely.intersection(geom, clip)
    geom = shapely.make_valid(shapely.simplify(geom, SIMPLIFY_DEG, preserve_topology=True))
    geom = as_multipolygon(geom)
    return None if geom.is_empty else geom


def zone_rows(src: dict, features: list[dict], clip) -> list[dict]:
    rows = []
    for i, f in enumerate(features):
        if not f.get("geometry"):
            continue
        props = f.get("properties") or {}
        ruled = src["rule"](props)
        if not ruled:
            continue
        level, name, extra = ruled
        geom = clip_geometry(f["geometry"], clip)
        if geom is None:
            continue
        ref = str(props.get("FLD_AR_ID") or props.get("OBJECTID") or f.get("id") or i)
        rows.append({"hazard": src["hazard"], "kind": src["kind"], "source": src["key"], "source_ref": ref,
                     "name": name[:255], "level": level, "license": src["license"], "geometry": geom,
                     "properties": {k: v for k, v in extra.items() if v is not None}})
    return rows


def dissolve(rows: list[dict]) -> list[dict]:
    """Merge many small polygons per ~1 km tile (by the centroid) and level."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        c = r["geometry"].centroid
        key = (r["level"], int(c.x // DISSOLVE_TILE_DEG), int(c.y // DISSOLVE_TILE_DEG))
        groups.setdefault(key, []).append(r)
    out = []
    for (level, tx, ty), group in sorted(groups.items()):
        merged = shapely.union_all([g["geometry"] for g in group])
        merged = as_multipolygon(shapely.make_valid(shapely.simplify(merged, SIMPLIFY_DEG, preserve_topology=True)))
        if merged.is_empty:
            continue
        first = group[0]
        out.append({**first, "source_ref": f"tile-{tx}-{ty}-{level}", "name": min(g["name"] for g in group),
                    "geometry": merged, "properties": {"mergedFeatures": len(group)}})
    return out


def footprints(rows: list[dict]) -> dict[str, object]:
    """One dissolved outline per zone kind (~10 m simplification), for outlook areas and quick tests."""
    by_kind: dict[str, list] = {}
    for r in rows:
        g = shapely.simplify(r["geometry"], FOOTPRINT_SIMPLIFY_DEG, preserve_topology=True)
        by_kind.setdefault(r["kind"], []).append(shapely.make_valid(shapely.set_precision(g, FOOTPRINT_GRID_DEG)))
    return {kind: as_multipolygon(shapely.make_valid(shapely.union_all(parts))) for kind, parts in by_kind.items()}


def previous_zones(path: Path, source: str) -> list[dict]:
    if not path.exists():
        return []
    import pyarrow.parquet as pq
    rows = []
    for r in pq.read_table(path, filters=[("source", "=", source)]).to_pylist():
        rows.append({**r, "properties": json.loads(r["properties"] or "{}"), "geometry": shapely.from_wkb(r["geometry"])})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", help="comma-separated source keys to (re)load; the others keep their previous zones")
    args = ap.parse_args(argv)
    only = set(args.only.split(",")) if args.only else None
    if only and not only <= {s["key"] for s in ZONE_SOURCES}:
        ap.error(f"unknown source; use {', '.join(s['key'] for s in ZONE_SOURCES)}")

    out = config.backend_data()
    zones_path = out / geodata.ZONES_FILE
    west, south, east, north = SEATTLE_BBOX
    clip_box = (west - CLIP_MARGIN, south - CLIP_MARGIN, east + CLIP_MARGIN, north + CLIP_MARGIN)
    clip = box(*clip_box)
    started = time.time()
    rows: list[dict] = []
    entries: list[dict] = []
    failed = False
    with http_client(180) as client:
        for src in ZONE_SOURCES:
            entry = {"key": src["key"], "name": src["name"], "category": "zones", "url": src["url"],
                     "license": src["license"], "attribution": ATTRIBUTION[src["license"]]}
            if only and src["key"] not in only:
                rows += previous_zones(zones_path, src["key"])
                continue
            t0 = time.time()
            try:
                features = fetch_arcgis(client, src["url"], clip_box, src["fields"], src.get("where", "1=1"),
                                        src.get("page", 1000))
                got = zone_rows(src, features, clip)
                if src.get("dissolve"):
                    got = dissolve(got)
                if not got:
                    raise RuntimeError("no zones")
                rows += got
                entries.append({**entry, "status": "ok", "count": len(got), "fetchedAt": now_iso()})
                print(f"  {src['key']}: {len(features)} features -> {len(got)} zones {count_by(got, 'level')} "
                      f"({time.time() - t0:.0f} s)")
            except Exception as exc:  # noqa: BLE001 - one broken source must not stop the rest
                failed = True
                print(f"  {src['key']}: FAILED, keeping the previous zones: {exc}", file=sys.stderr)
                rows += previous_zones(zones_path, src["key"])
                entries.append({**entry, "status": "error"})

    if not rows:
        print("nothing to write", file=sys.stderr)
        return 1
    write_zones(rows, out)
    t0 = time.time()
    write_footprints(footprints(rows), out)
    update_sources(entries, out)
    print(f"  footprints: {time.time() - t0:.0f} s")
    print(f"hazard_zones.parquet: {len(rows)} zones by kind {count_by(rows, 'kind')}, by source {count_by(rows, 'source')}")
    print(f"written to {out} in {time.time() - started:.1f} s")
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
