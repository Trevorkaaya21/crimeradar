"""Build the safe places and parking files for survival mode and the scoring API.

Sources (free and open, no API keys):

  * OpenStreetMap through the Overpass API, for a bounding box: hospitals (with an emergency
    department), police, fire stations, community centres, emergency assembly points, emergency
    shelters, bomb shelters, public bunkers, underground rail stations and social-services shelters.
    Bus, picnic and other weather shelters are skipped. Data (c) OpenStreetMap contributors, ODbL 1.0.
  * In the same Overpass query: amenity=parking (surface, multi-storey and underground lots, and lots
    with no parking type; private lots skipped), written to parking.parquet as points.
  * The City of Seattle's open GIS layers: emergency hubs, fire stations, police precincts,
    hospitals and community centres. When an official place and an OSM place of the same kind are
    within 150 m, `app.geodata` hides the OSM one.

Writes safe_places.parquet, parking.parquet and sources.json to config.backend_data(). When a source
fails, its rows from the previous build are kept.

Usage, from the repository root:

    CRIMERADAR_DATA_DIR=/path/to/data .venv/bin/python backend/scripts/build_safe_places.py
    ... build_safe_places.py --bbox -122.46,47.48,-122.22,47.75 --no-official
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.common import (SEATTLE_BBOX, count_by, get_json, http_client, now_iso, update_sources,  # noqa: E402
                            write_parking, write_places)

from app import config, geodata  # noqa: E402

KIND_LABELS = geodata.KIND_LABELS

# Public Overpass instances, tried in order. Override with --overpass-url.
OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.openstreetmap.fr/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)

OSM_LICENSE = "Open Database License (ODbL) 1.0, https://www.openstreetmap.org/copyright"
OSM_ATTRIBUTION = geodata.OSM_ATTRIBUTION
SEATTLE_LICENSE = "City of Seattle open GIS data, provided as is without warranty (City of Seattle Open Data Policy)"
SEATTLE_ATTRIBUTION = "City of Seattle Open Data"

PUBLIC_ACCESS = {"yes", "public", "permissive", "designated"}
NO_ACCESS = {"private", "no", "military", "customers", "permit"}
SIMPLE_AMENITY = {"hospital": "hospital", "police": "police", "fire_station": "fire_station",
                  "community_centre": "community_centre"}

PARKING_TYPES = {"surface", "multi-storey", "underground"}
PARKING_NO_ACCESS = {"private", "no"}


# ---- OpenStreetMap: query and tag rules -----------------------------------------------------

def overpass_query(bbox: tuple[float, float, float, float], timeout: int) -> str:
    """bbox is (west, south, east, north); Overpass wants south,west,north,east."""
    west, south, east, north = bbox
    b = ",".join(f"{v:.6f}" for v in (south, west, north, east))
    return f"""[out:json][timeout:{timeout}];
(
  nwr["amenity"~"^(hospital|police|fire_station|community_centre|refugee_site)$"]({b});
  nwr["emergency"~"^(assembly_point|shelter)$"]({b});
  nwr["amenity"="shelter"]["shelter_type"="bomb_shelter"]({b});
  nwr["military"="bunker"]({b});
  nwr["building"="bunker"]({b});
  nwr["social_facility"="shelter"]({b});
  nwr["railway"="station"]({b});
  nwr["public_transport"="station"]["location"="underground"]({b});
  nwr["amenity"="parking"]({b});
);
out center tags;"""


def classify_osm(tags: dict) -> str | None:
    """OSM tags -> safe place kind, or None to skip (bus/picnic shelters, private bunkers, ...)."""
    access = (tags.get("access") or "").lower()
    if access in NO_ACCESS:
        return None
    amenity = tags.get("amenity")
    shelter_type = tags.get("shelter_type")
    if shelter_type == "bomb_shelter" and (amenity == "shelter" or tags.get("building") == "bunker"
                                           or tags.get("military") == "bunker"):
        return "bomb_shelter"
    if amenity == "hospital" and tags.get("emergency") == "no":
        return None  # no emergency department
    if amenity in SIMPLE_AMENITY:
        return SIMPLE_AMENITY[amenity]
    if tags.get("emergency") == "assembly_point":
        return "assembly_point"
    if tags.get("military") == "bunker" or tags.get("building") == "bunker":
        # Most bunkers are historic or military; only ones open to the public count.
        return "bunker" if access in PUBLIC_ACCESS else None
    if tags.get("emergency") == "shelter" or amenity == "refugee_site":
        return "shelter"
    if tags.get("social_facility") == "shelter":
        return "social_shelter"  # homeless / supportive housing: listed, never a disaster refuge
    if is_underground_station(tags):
        return "underground_station"
    return None  # plain amenity=shelter (bus stop, picnic, gazebo, weather) and the rest


UNDERGROUND_CSV = Path(__file__).resolve().parent / "underground_stations.csv"


def load_known_underground(path: Path = UNDERGROUND_CSV) -> frozenset[str]:
    """Station names known to be underground (underground_stations.csv next to this script)."""
    if not path.exists():
        return frozenset()
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln and not ln.startswith("#")]
    return frozenset(row["name"].strip() for row in csv.DictReader(lines))


KNOWN_UNDERGROUND = load_known_underground()


def _below_ground(value: str | None) -> bool:
    try:
        return value is not None and float(value.split(";")[0]) < 0
    except ValueError:
        return False


def is_underground_station(tags: dict) -> bool:
    """A rail or metro station below ground: subway, location=underground, a negative level (not
    layer: layer is drawing order), or a name in underground_stations.csv. Monorail and funicular
    stations never count."""
    if tags.get("railway") != "station" and tags.get("public_transport") != "station":
        return False
    if tags.get("station") in ("monorail", "funicular"):
        return False
    return (tags.get("station") == "subway"
            or (tags.get("location") or "").lower() == "underground"
            or _below_ground(tags.get("level"))
            or tags.get("name") in KNOWN_UNDERGROUND)


def osm_address(tags: dict) -> str | None:
    if tags.get("addr:full"):
        return tags["addr:full"]
    street = " ".join(p for p in (tags.get("addr:housenumber"), tags.get("addr:street")) if p)
    parts = [p for p in (street, tags.get("addr:city")) if p]
    return ", ".join(parts) or None


def parse_int(value) -> int | None:
    if value is None:
        return None
    match = re.match(r"^\s*(\d+)", str(value))
    return int(match.group(1)) if match else None


def element_point(el: dict) -> tuple[float, float] | None:
    """(lat, lng) of a node, or the center Overpass computed for a way or relation."""
    if el.get("type") == "node":
        lat, lng = el.get("lat"), el.get("lon")
    else:
        center = el.get("center") or {}
        lat, lng = center.get("lat"), center.get("lon")
    return None if lat is None or lng is None else (lat, lng)


def osm_rows(elements: list[dict]) -> list[dict]:
    rows = []
    for el in elements:
        tags = el.get("tags") or {}
        kind = classify_osm(tags)
        point = element_point(el)
        if kind is None or point is None:
            continue
        rows.append({
            "source": "osm",
            "source_ref": f"{el['type']}/{el['id']}",
            "kind": kind,
            "name": tags.get("name") or tags.get("official_name") or tags.get("operator") or KIND_LABELS[kind],
            "address": osm_address(tags),
            "phone": tags.get("phone") or tags.get("contact:phone"),
            "opening_hours": tags.get("opening_hours"),
            "capacity": parse_int(tags.get("capacity")),
            "wheelchair": tags.get("wheelchair"),
            "tags": tags,
            "lat": point[0],
            "lng": point[1],
        })
    return rows


def classify_parking(tags: dict) -> str | None:
    """'surface', 'multi-storey', 'underground' or '' (untagged, which OSM treats as surface) for a
    public lot; None for private lots, street-side parking, garages and anything else."""
    if tags.get("amenity") != "parking":
        return None
    if (tags.get("access") or "").lower() in PARKING_NO_ACCESS:
        return None
    parking = (tags.get("parking") or "").strip().lower()
    if not parking:
        return ""
    return parking if parking in PARKING_TYPES else None


def parking_rows(elements: list[dict]) -> list[dict]:
    """amenity=parking elements -> rows (areas become their center point)."""
    rows = []
    for el in elements:
        tags = el.get("tags") or {}
        parking = classify_parking(tags)
        point = element_point(el)
        if parking is None or point is None:
            continue
        rows.append({
            "osm_ref": f"{el['type']}/{el['id']}",
            "name": tags.get("name") or tags.get("operator"),
            "parking": parking or None,
            "capacity": parse_int(tags.get("capacity")),
            "fee": tags.get("fee"),
            "access": tags.get("access"),
            "lat": point[0],
            "lng": point[1],
        })
    return rows


def fetch_osm(client, bbox, urls, timeout: int) -> tuple[list[dict], str]:
    """Elements from the first Overpass instance that answers with JSON."""
    errors = []
    for url in urls:
        try:
            response = client.post(url, data={"data": overpass_query(bbox, timeout)}, timeout=timeout + 30)
            response.raise_for_status()
            body = response.json()  # some instances answer HTML ("white-listed usages only")
            if body.get("remark") and not body.get("elements"):
                raise RuntimeError(body["remark"])
            if not body.get("elements"):
                raise RuntimeError("no elements returned")
            return body["elements"], url
        except Exception as exc:  # noqa: BLE001 - try the next mirror
            errors.append(f"{url}: {exc}")
            print(f"  overpass failed: {url}: {str(exc)[:200]}", file=sys.stderr)
    raise RuntimeError("every Overpass instance failed:\n  " + "\n  ".join(errors))


# ---- City of Seattle official lists ---------------------------------------------------------

NAME_KEYS = ("name", "Name", "NAME", "SiteName", "FACILITY", "facility", "title", "Title")
ADDRESS_KEYS = ("address", "Address", "ADDRESS", "SiteAddress", "location", "LOCATION")
PHONE_KEYS = ("phone", "Phone", "PHONE", "TELEPHONE", "telephone")
HOURS_KEYS = ("opening_hours", "hours", "Hours", "HOURS")
CAPACITY_KEYS = ("capacity", "Capacity", "CAPACITY")
REF_KEYS = ("id", "ID", "GlobalID", "globalid", "OBJECTID", "ObjectID", "objectid", "FID")


def first(props: dict, keys) -> str | None:
    for key in keys:
        value = props.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return None


def geojson_rows(collection: dict, source: str, kind: str, fields: dict | None = None) -> list[dict]:
    """Point features -> rows. `fields` may set name/address/phone/ref property names, a `name`
    callable, a `skip` callable, a `city` property and a `phone_prefix` for local numbers."""
    fields = fields or {}
    if collection.get("properties", {}).get("exceededTransferLimit"):
        print(f"  warning: {source}: the server returned only part of the layer", file=sys.stderr)
    rows = []
    for i, feature in enumerate(collection.get("features") or []):
        geom = feature.get("geometry") or {}
        if geom.get("type") != "Point":
            continue
        lng, lat = geom["coordinates"][:2]
        props = feature.get("properties") or {}
        if fields.get("skip") and fields["skip"](props):
            continue

        def get(key, defaults):
            return first(props, [fields[key]] if fields.get(key) else defaults)

        ref = get("ref", REF_KEYS) or (str(feature["id"]) if feature.get("id") is not None else str(i))
        name = fields["name"](props) if callable(fields.get("name")) else get("name", NAME_KEYS)
        phone = get("phone", PHONE_KEYS)
        if phone and fields.get("phone_prefix") and re.fullmatch(r"\d{3}-\d{4}", phone):
            phone = fields["phone_prefix"] + phone
        address = get("address", ADDRESS_KEYS)
        if address and fields.get("city"):
            address = f"{address}, {props.get(fields['city']) or ''}".rstrip(", ")
        rows.append({
            "source": source,
            "source_ref": ref,
            "kind": kind,
            "name": name or KIND_LABELS[kind],
            "address": address,
            "phone": phone,
            "opening_hours": get("hours", HOURS_KEYS),
            "capacity": parse_int(get("capacity", CAPACITY_KEYS)),
            "wheelchair": None,
            "tags": props,
            "lat": float(lat),
            "lng": float(lng),
        })
    return rows


SEATTLE_ARCGIS = "https://services.arcgis.com/ZOyb2t4B0UYuYNYH/ArcGIS/rest/services/{}/FeatureServer/0/query"
ARCGIS_PARAMS = {"where": "1=1", "outFields": "*", "outSR": 4326, "f": "geojson"}

# (source key, name, layer, kind, field mapping). City of Seattle open GIS data.
SEATTLE_OFFICIAL = (
    ("seattle-emergency-hubs", "Seattle Community Emergency Hubs", "EmergencyHubs_view", "emergency_hub",
     {"name": lambda p: f"{p.get('SiteName') or 'Community'} Emergency Hub", "address": "SiteAddress",
      "ref": "GlobalID"}),
    ("seattle-fire-stations", "Seattle Fire Department stations", "Fire_Stations", "fire_station",
     {"name": lambda p: "Seattle Fire " + ("Headquarters" if p.get("STNID") == "SFD HQ"
                                           else "Station " + (p.get("STNID") or "").replace("SFD ", "")),
      "address": "ADDRESS", "ref": "STNID"}),
    ("seattle-police-precincts", "Seattle Police Department precincts", "SPD_Precinct_Points", "police",
     {"name": lambda p: f"Seattle Police {p.get('facility') or 'Precinct'}", "address": "location",
      "ref": "facility"}),
    ("seattle-hospitals", "Hospitals (City of Seattle GIS)", "Hospital", "hospital",
     {"name": "FACILITY", "address": "ADDRESS", "city": "CITY", "phone": "TELEPHONE", "ref": "GlobalID"}),
    ("seattle-community-centers", "Seattle Parks community centers", "Community_Centers", "community_centre",
     {"name": "NAME", "address": "ADDRESS", "phone": "PHONE", "phone_prefix": "206-", "ref": "NAME",
      "skip": lambda p: (p.get("OPEN_") or "").lower() == "closed"}),
)


# ---- build -------------------------------------------------------------------------------

def previous_rows(path: Path, source: str) -> list[dict]:
    """Rows of one source from the previous build (kept when that source fails now)."""
    if not path.exists():
        return []
    import json

    import pyarrow.parquet as pq
    rows = []
    for r in pq.read_table(path).to_pylist():
        if r["source"] == source:
            r["tags"] = json.loads(r.get("tags") or "{}")
            rows.append(r)
    return rows


def previous_parking(path: Path) -> list[dict]:
    if not path.exists():
        return []
    import pyarrow.parquet as pq
    return pq.read_table(path).to_pylist()


def parse_bbox(text: str) -> tuple[float, float, float, float]:
    try:
        west, south, east, north = (float(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("bbox must be west,south,east,north") from None
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise argparse.ArgumentTypeError("bbox must be west,south,east,north with west < east, south < north")
    return west, south, east, north


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bbox", type=parse_bbox, default=SEATTLE_BBOX,
                        help="OSM area as west,south,east,north (default: Seattle)")
    parser.add_argument("--no-osm", action="store_true", help="skip OpenStreetMap (keeps the previous OSM rows)")
    parser.add_argument("--no-official", action="store_true", help="skip the City of Seattle layers")
    parser.add_argument("--overpass-url", action="append", help="Overpass endpoint(s) to try instead of the defaults")
    parser.add_argument("--timeout", type=int, default=180, help="Overpass query timeout in seconds")
    args = parser.parse_args(argv)

    out = config.backend_data()
    places_path, parking_path = out / geodata.PLACES_FILE, out / geodata.PARKING_FILE
    started = time.time()
    places: list[dict] = []
    parking: list[dict] = []
    sources: list[dict] = []
    failed = False
    with http_client(args.timeout + 30) as client:
        osm_entry = {"key": "osm", "name": "OpenStreetMap safe places (Overpass API)", "category": "places",
                     "url": "https://www.openstreetmap.org", "license": OSM_LICENSE, "attribution": OSM_ATTRIBUTION}
        parking_entry = {"key": "osm-parking", "name": "OpenStreetMap parking lots (Overpass API)",
                         "category": "parking", "url": "https://www.openstreetmap.org", "license": OSM_LICENSE,
                         "attribution": OSM_ATTRIBUTION}
        if args.no_osm:
            places += previous_rows(places_path, "osm")
            parking += previous_parking(parking_path)
        else:
            print(f"OpenStreetMap, bbox {','.join(map(str, args.bbox))} ...")
            try:
                elements, url = fetch_osm(client, args.bbox, args.overpass_url or OVERPASS_URLS, args.timeout)
                rows, lots = osm_rows(elements), parking_rows(elements)
                places += rows
                parking += lots
                print(f"  {len(elements)} elements from {url}: {len(rows)} places {count_by(rows, 'kind')}, "
                      f"{len(lots)} parking lots {count_by(lots, 'parking')}")
                sources += [{**osm_entry, "status": "ok", "count": len(rows), "fetchedAt": now_iso()},
                            {**parking_entry, "status": "ok", "count": len(lots), "fetchedAt": now_iso()}]
            except Exception as exc:  # noqa: BLE001 - keep the previous OSM rows
                failed = True
                print(f"  OpenStreetMap FAILED, keeping the previous rows: {exc}", file=sys.stderr)
                places += previous_rows(places_path, "osm")
                parking += previous_parking(parking_path)
                sources += [{**osm_entry, "status": "error"}, {**parking_entry, "status": "error"}]

        for key, name, layer, kind, fields in SEATTLE_OFFICIAL:
            if args.no_official:
                places += previous_rows(places_path, key)
                continue
            entry = {"key": key, "name": name, "category": "places", "url": SEATTLE_ARCGIS.format(layer)[:-6],
                     "license": SEATTLE_LICENSE, "attribution": SEATTLE_ATTRIBUTION}
            try:
                rows = geojson_rows(get_json(client, SEATTLE_ARCGIS.format(layer), ARCGIS_PARAMS), key, kind, fields)
                if not rows:
                    raise RuntimeError("no features")
                places += rows
                sources.append({**entry, "status": "ok", "count": len(rows), "fetchedAt": now_iso()})
                print(f"  {key}: {len(rows)} {kind}")
            except Exception as exc:  # noqa: BLE001 - keep the previous rows of this source
                failed = True
                print(f"  {key}: FAILED, keeping the previous rows: {exc}", file=sys.stderr)
                places += previous_rows(places_path, key)
                sources.append({**entry, "status": "error"})

    if not places:
        print("nothing to write", file=sys.stderr)
        return 1
    write_places(places, out)
    if parking:
        write_parking(parking, out)
    update_sources(sources, out)

    geodata.reload()
    visible = [{"kind": p.kind} for p in geodata.all_places()]
    print(f"safe_places.parquet: {len(places)} rows {count_by(places, 'kind')}")
    print(f"  shown after hiding OSM duplicates of official places: {len(visible)} {count_by(visible, 'kind')}")
    print(f"parking.parquet: {len(parking)} lots {count_by(parking, 'parking')}")
    print(f"written to {out} in {time.time() - started:.1f} s")
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
