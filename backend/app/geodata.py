"""Shared geodata for survival mode and scoring: safe places, parking lots and hazard zones.

Files (built by backend/scripts/, read from config.backend_data(), never committed):

    safe_places.parquet   one row per place, points as lat/lng columns
        place_id int64 (stable across builds), source ('osm', 'seattle-emergency-hubs', ...),
        source_ref ('node/123', an official id), kind (KINDS), name, address, phone, opening_hours,
        capacity int32, wheelchair (OSM yes/limited/no), tags (raw source attributes, JSON text),
        lat, lng float64
    parking.parquet       one row per public OSM amenity=parking lot (areas as their center point)
        parking_id int64, osm_ref, name, parking ('surface', 'multi-storey', 'underground' or null
        when untagged, which OSM treats as surface), capacity int32, fee, access, lat, lng
    hazard_zones.parquet  one row per official hazard-zone polygon (GeoParquet 1.0)
        zone_id int64, hazard (primary hazard key), kind (ZONE_KINDS), source, source_ref, name,
        level ('high', 'moderate' or 'low'), properties (JSON text), license,
        geometry (WKB MultiPolygon)
    hazard_zone_footprints.parquet  one dissolved, ~10 m simplified outline per zone kind
        kind, geometry (WKB MultiPolygon)
    sources.json          {"sources": [{key, name, category ('places', 'parking' or 'zones'), url,
                          license, attribution, status, count, fetchedAt}]}

CRS: WGS84. Columns are lat/lng; shapely geometries are (x=lng, y=lat). In this API a point is
(lat, lng), a line is a sequence of (lat, lng) as in app.geo, and a bbox is (west, south, east, north).

Files are loaded on first use, kept in memory and reloaded when they change on disk (or on reload()).
A missing file means no rows: helpers return empty results, and available() says what is loaded.

Rules kept from the original database design:
  * An OSM place is hidden when an official place of the same kind (assembly points and emergency
    hubs count as one kind) lies within DEDUP_RADIUS_M (150 m).
  * social_shelter (homeless and supportive housing) is never a disaster refuge: it is left out of
    DEFAULT_KINDS and of every hazard's place kinds, and is shown only when asked for by name.
  * Nearest places for a hazard: within PREFERRED_RADIUS_M, better-ranked kinds win, then distance;
    further places follow by distance only.

Distances are straight-line (haversine) meters. OSM data is (c) OpenStreetMap contributors, ODbL:
show OSM_ATTRIBUTION wherever places or parking lots are shown.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely.geometry import LineString, Point, box, mapping

from . import config
from .geo import EARTH_M

PLACES_FILE = "safe_places.parquet"
PARKING_FILE = "parking.parquet"
ZONES_FILE = "hazard_zones.parquet"
FOOTPRINTS_FILE = "hazard_zone_footprints.parquet"
SOURCES_FILE = "sources.json"

OSM_ATTRIBUTION = "© OpenStreetMap contributors, ODbL 1.0 (https://www.openstreetmap.org/copyright)"

# Hazard keys in display order, shared with alerts and survival mode.
HAZARDS: dict[str, str] = {
    "earthquake": "Earthquake",
    "tsunami": "Tsunami",
    "flood": "Flood",
    "storm": "Severe storm, tornado or hurricane",
    "winter": "Winter storm or extreme cold",
    "wildfire": "Wildfire",
    "heat": "Extreme heat",
    "air_quality": "Air quality or smoke",
    "hazmat": "Hazardous materials, chemical or radiological",
    "volcano": "Volcano",
    "conflict": "Conflict, attack or civil danger",
    "crime": "Crime or police activity",
    "other": "Other emergency",
}
HAZARD_KEYS = tuple(HAZARDS)

KIND_LABELS: dict[str, str] = {
    "shelter": "Shelter",
    "bomb_shelter": "Bomb shelter",
    "bunker": "Bunker",
    "assembly_point": "Emergency assembly point",
    "emergency_hub": "Emergency hub",
    "hospital": "Hospital",
    "police": "Police station",
    "fire_station": "Fire station",
    "community_centre": "Community centre",
    "underground_station": "Underground station",
    "social_shelter": "Social services shelter",
}
KINDS = tuple(KIND_LABELS)
DEFAULT_KINDS = tuple(k for k in KINDS if k != "social_shelter")

# Which kinds of place to go to for each hazard, most suitable first.
HAZARD_PLACE_KINDS: dict[str, tuple[str, ...]] = {
    # Open ground away from buildings first; hubs have volunteers and supplies.
    "earthquake": ("assembly_point", "emergency_hub", "hospital", "fire_station"),
    # High ground or inland beats any building; these are where help gathers outside the zone.
    "tsunami": ("emergency_hub", "shelter", "assembly_point"),
    "flood": ("emergency_hub", "shelter", "assembly_point", "community_centre"),
    # Sturdy building, lowest floor or underground for tornadoes.
    "storm": ("shelter", "bomb_shelter", "community_centre", "emergency_hub", "hospital"),
    "winter": ("shelter", "community_centre", "emergency_hub", "hospital"),          # warming centres
    "wildfire": ("shelter", "community_centre", "emergency_hub", "hospital"),
    "heat": ("community_centre", "shelter", "hospital"),                             # cooling centres
    "air_quality": ("community_centre", "shelter", "hospital"),                      # clean-air centres
    "hazmat": ("shelter", "hospital", "emergency_hub"),                              # shelter in place first
    "volcano": ("shelter", "emergency_hub", "community_centre", "hospital"),         # ashfall: stay indoors
    # Underground first; without public bomb shelters (as in Seattle) deep transit stations are the
    # usual civil-defence advice.
    "conflict": ("bomb_shelter", "bunker", "underground_station", "shelter", "hospital"),
    "crime": ("police", "fire_station", "hospital"),                                 # staffed around the clock
    "other": ("emergency_hub", "shelter", "hospital", "police", "fire_station"),
}

ZONE_KINDS = ("tsunami_inundation", "liquefaction", "landslide", "flood_zone", "lahar")
ZONE_LEVELS = ("low", "moderate", "high")  # display order: high is drawn last, on top
# Which zone kinds count for which hazard (a landslide slope matters in heavy rain and in an earthquake).
HAZARD_ZONE_KINDS: dict[str, tuple[str, ...]] = {
    "tsunami": ("tsunami_inundation",),
    "earthquake": ("liquefaction", "landslide"),
    "flood": ("flood_zone", "landslide"),
    "volcano": ("lahar",),
}

PREFERRED_RADIUS_M = 2000  # better-ranked kinds win only within this distance (~25 min walk)
DEDUP_RADIUS_M = 150       # an official place hides OSM places of the same kind this close
MAX_BBOX_PLACES = 2000
_HUB_KINDS = {"assembly_point", "emergency_hub"}


# ---- records --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Place:
    place_id: int
    source: str
    source_ref: str
    kind: str
    name: str
    lat: float
    lng: float
    address: str | None = None
    phone: str | None = None
    opening_hours: str | None = None
    capacity: int | None = None
    wheelchair: str | None = None
    distance_m: float | None = None  # set by the point queries

    @property
    def kind_label(self) -> str:
        return KIND_LABELS.get(self.kind) or self.kind.replace("_", " ").capitalize()

    def as_json(self) -> dict:
        """The API shape (camelCase); distanceM only when a point query set it."""
        out = {"id": self.place_id, "name": self.name, "kind": self.kind, "kindLabel": self.kind_label,
               "lat": round(self.lat, 6), "lng": round(self.lng, 6)}
        if self.distance_m is not None:
            out["distanceM"] = round(self.distance_m)
        out.update({"address": self.address, "phone": self.phone, "openingHours": self.opening_hours,
                    "source": self.source})
        return out


@dataclass(frozen=True)
class ParkingLot:
    parking_id: int
    osm_ref: str
    lat: float
    lng: float
    name: str | None = None
    parking: str | None = None
    capacity: int | None = None
    fee: str | None = None
    access: str | None = None
    distance_m: float | None = None

    def as_json(self) -> dict:
        out = {"id": self.parking_id, "name": self.name, "parking": self.parking, "capacity": self.capacity,
               "fee": self.fee, "access": self.access, "lat": round(self.lat, 6), "lng": round(self.lng, 6)}
        if self.distance_m is not None:
            out["distanceM"] = round(self.distance_m)
        return out


@dataclass(frozen=True)
class Zone:
    zone_id: int
    hazard: str
    kind: str
    source: str
    source_ref: str
    name: str
    level: str
    license: str
    geometry: Any = field(repr=False)  # shapely MultiPolygon, lon/lat
    properties: dict = field(default_factory=dict, compare=False)

    def as_feature(self, simplify_deg: float | None = None, hazard: str | None = None,
                   precision: int = 5) -> dict:
        """GeoJSON Feature; `hazard` overrides the zone's own hazard (zones listed for another hazard)."""
        geom = self.geometry
        if simplify_deg:
            geom = shapely.simplify(geom, simplify_deg, preserve_topology=True)
        geom = shapely.transform(geom, lambda xy: np.round(xy, precision))
        if geom.geom_type == "Polygon":
            geom = shapely.MultiPolygon([geom])
        return {"type": "Feature", "id": self.zone_id, "geometry": mapping(geom),
                "properties": {"id": self.zone_id, "hazard": hazard or self.hazard, "kind": self.kind,
                               "level": self.level, "name": self.name, "source": self.source}}


# ---- loading --------------------------------------------------------------------------------

class _Data:
    def __init__(self, directory: Path):
        self.directory = directory
        self.places = self._load_places(directory / PLACES_FILE)
        self.place_lat = np.array([p.lat for p in self.places], dtype=float)
        self.place_lng = np.array([p.lng for p in self.places], dtype=float)
        self.place_kind = np.array([p.kind for p in self.places], dtype=object)
        self.place_visible = _visible_mask(self.places)
        self.parking = self._load_parking(directory / PARKING_FILE)
        self.parking_lat = np.array([p.lat for p in self.parking], dtype=float)
        self.parking_lng = np.array([p.lng for p in self.parking], dtype=float)
        self.zones = self._load_zones(directory / ZONES_FILE)
        self.zone_tree = shapely.STRtree([z.geometry for z in self.zones])
        self.footprints = self._load_footprints(directory / FOOTPRINTS_FILE)
        path = directory / SOURCES_FILE
        self.sources = json.loads(path.read_text()).get("sources", []) if path.exists() else []

    @staticmethod
    def _rows(path: Path) -> list[dict]:
        if not path.exists():
            return []
        import pyarrow.parquet as pq
        return pq.read_table(path).to_pylist()

    def _load_places(self, path: Path) -> list[Place]:
        return [Place(place_id=r["place_id"], source=r["source"], source_ref=r["source_ref"], kind=r["kind"],
                      name=r["name"], lat=r["lat"], lng=r["lng"], address=r.get("address"), phone=r.get("phone"),
                      opening_hours=r.get("opening_hours"), capacity=r.get("capacity"),
                      wheelchair=r.get("wheelchair")) for r in self._rows(path)]

    def _load_parking(self, path: Path) -> list[ParkingLot]:
        return [ParkingLot(parking_id=r["parking_id"], osm_ref=r["osm_ref"], lat=r["lat"], lng=r["lng"],
                           name=r.get("name"), parking=r.get("parking"), capacity=r.get("capacity"),
                           fee=r.get("fee"), access=r.get("access")) for r in self._rows(path)]

    def _load_zones(self, path: Path) -> list[Zone]:
        rows = self._rows(path)
        geoms = shapely.from_wkb([r["geometry"] for r in rows]) if rows else []
        return [Zone(zone_id=r["zone_id"], hazard=r["hazard"], kind=r["kind"], source=r["source"],
                     source_ref=r["source_ref"], name=r["name"], level=r["level"], license=r["license"],
                     geometry=g, properties=json.loads(r.get("properties") or "{}")) for r, g in zip(rows, geoms)]

    def _load_footprints(self, path: Path) -> dict:
        return {r["kind"]: shapely.from_wkb(r["geometry"]) for r in self._rows(path)}


def _visible_mask(places: list[Place]) -> np.ndarray:
    """False for OSM places with an official place of the same kind within DEDUP_RADIUS_M."""
    visible = np.ones(len(places), dtype=bool)
    group = [("hub" if p.kind in _HUB_KINDS else p.kind) for p in places]
    official: dict[str, list[int]] = {}
    for i, p in enumerate(places):
        if p.source != "osm":
            official.setdefault(group[i], []).append(i)
    for g, idx in official.items():
        lat = np.array([places[i].lat for i in idx])
        lng = np.array([places[i].lng for i in idx])
        for i, p in enumerate(places):
            if p.source == "osm" and group[i] == g and _haversine(p.lat, p.lng, lat, lng).min() <= DEDUP_RADIUS_M:
                visible[i] = False
    return visible


def _haversine(lat: float, lng: float, lats: np.ndarray, lngs: np.ndarray) -> np.ndarray:
    la1, lo1 = np.radians(lat), np.radians(lng)
    la2, lo2 = np.radians(lats), np.radians(lngs)
    h = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return 2 * EARTH_M * np.arcsin(np.sqrt(np.minimum(h, 1.0)))


_lock = threading.Lock()
_cached: tuple[tuple, _Data] | None = None


def _signature(directory: Path) -> tuple:
    out = [str(directory)]
    for name in (PLACES_FILE, PARKING_FILE, ZONES_FILE, FOOTPRINTS_FILE, SOURCES_FILE):
        try:
            st = (directory / name).stat()
            out.append((name, st.st_mtime_ns, st.st_size))
        except FileNotFoundError:
            out.append((name, None))
    return tuple(out)


def _data() -> _Data:
    global _cached
    directory = config.backend_data()
    sig = _signature(directory)
    with _lock:
        if _cached is None or _cached[0] != sig:
            _cached = (sig, _Data(directory))
        return _cached[1]


def reload() -> None:
    """Forget the loaded files; the next call reads them again."""
    global _cached
    with _lock:
        _cached = None


def available() -> dict[str, bool]:
    """Which data sets have rows: {'places', 'parking', 'zones', 'footprints'}."""
    d = _data()
    return {"places": bool(d.places), "parking": bool(d.parking), "zones": bool(d.zones),
            "footprints": bool(d.footprints)}


def sources(categories: Iterable[str] | None = None) -> list[dict]:
    """Entries of sources.json (licence, attribution, last fetch), optionally of some categories."""
    wanted = set(categories) if categories is not None else None
    return [s for s in _data().sources if wanted is None or s.get("category") in wanted]


def attribution(categories: Iterable[str]) -> str:
    """One display line with every required attribution of these categories."""
    cats = set(categories)
    parts = [OSM_ATTRIBUTION] if cats & {"places", "parking"} else []
    for s in sources(cats):
        text = s.get("attribution")
        if text and text not in parts:
            parts.append(text)
    return "; ".join(parts)


# ---- validation -----------------------------------------------------------------------------

def check_hazard(hazard: str | None) -> str | None:
    """Lower-cased hazard key, or ValueError for an unknown one."""
    if hazard is None:
        return None
    key = hazard.strip().lower()
    if key not in HAZARDS:
        raise ValueError(f"unknown hazard '{hazard}'; use {', '.join(HAZARD_KEYS)}")
    return key


def check_kinds(kinds: Iterable[str] | None) -> list[str] | None:
    """Sorted, de-duplicated place kinds (None for none), or ValueError for an unknown one."""
    if kinds is None:
        return None
    out = set()
    for kind in kinds:
        k = kind.strip().lower()
        if k not in KIND_LABELS:
            raise ValueError(f"unknown place kind '{kind}'; use {', '.join(KINDS)}")
        out.add(k)
    return sorted(out) or None


# ---- places ---------------------------------------------------------------------------------

def _with_distance(p, d: float):
    return replace(p, distance_m=float(d))


def all_places(kinds: Iterable[str] | None = None) -> list[Place]:
    """Every visible place (OSM duplicates of official places hidden), of `kinds` or of every kind."""
    d = _data()
    wanted = set(check_kinds(kinds) or KINDS)
    return [p for p, v in zip(d.places, d.place_visible) if v and p.kind in wanted]


def _candidates(d: _Data, kinds: Iterable[str]) -> np.ndarray:
    return np.nonzero(d.place_visible & np.isin(d.place_kind, list(kinds)))[0] if d.places else np.array([], int)


def places_in_bbox(bbox: Sequence[float], kinds: Iterable[str] | None = None,
                   limit: int = MAX_BBOX_PLACES) -> tuple[list[Place], bool]:
    """Visible places inside (west, south, east, north), of `kinds` (default DEFAULT_KINDS), closest to
    the box center first; at most `limit`. Returns (places, truncated)."""
    west, south, east, north = bbox
    d = _data()
    idx = _candidates(d, check_kinds(kinds) or DEFAULT_KINDS)
    if idx.size == 0:
        return [], False
    inside = idx[(d.place_lng[idx] >= west) & (d.place_lng[idx] <= east)
                 & (d.place_lat[idx] >= south) & (d.place_lat[idx] <= north)]
    dist = _haversine((south + north) / 2, (west + east) / 2, d.place_lat[inside], d.place_lng[inside])
    order = sorted(range(len(inside)), key=lambda j: (dist[j], d.places[inside[j]].place_id))
    return [d.places[inside[j]] for j in order[:limit]], len(order) > limit


def places_near(lat: float, lng: float, radius_m: float, kinds: Iterable[str] | None = None) -> list[Place]:
    """Visible places within radius_m of the point, of `kinds` (default DEFAULT_KINDS), nearest first,
    each with distance_m."""
    d = _data()
    idx = _candidates(d, check_kinds(kinds) or DEFAULT_KINDS)
    if idx.size == 0:
        return []
    dist = _haversine(lat, lng, d.place_lat[idx], d.place_lng[idx])
    hits = [(dist[j], d.places[i].place_id, i) for j, i in enumerate(idx) if dist[j] <= radius_m]
    return [_with_distance(d.places[i], dm) for dm, _, i in sorted(hits)]


def nearest_for_hazard(lat: float, lng: float, hazard: str | None = None, kinds: Iterable[str] | None = None,
                       limit: int = 5) -> list[Place]:
    """The nearest suitable places for a hazard, each with distance_m.

    Within PREFERRED_RADIUS_M, places are ordered by how suitable their kind is for the hazard
    (HAZARD_PLACE_KINDS order), then by distance. When fewer than `limit` suitable places are that
    close, the nearest ones further away follow, by distance. Without a hazard every kind in `kinds`
    (default DEFAULT_KINDS) counts and only distance matters. With both, `kinds` narrows the hazard's
    kinds. ValueError for an unknown hazard or kind.
    """
    hazard = check_hazard(hazard)
    wanted = check_kinds(kinds)
    if hazard is None:
        ranks = {k: 1 for k in (wanted or DEFAULT_KINDS)}
    else:
        ranks = {k: r for r, k in enumerate(HAZARD_PLACE_KINDS[hazard], 1) if wanted is None or k in wanted}
    d = _data()
    idx = _candidates(d, ranks)
    if idx.size == 0 or limit <= 0:
        return []
    dist = _haversine(lat, lng, d.place_lat[idx], d.place_lng[idx])
    # The `limit` nearest of each kind, then rank-within-radius, distance, id.
    per_kind: dict[str, list[tuple[float, int, int]]] = {}
    for j, i in enumerate(idx):
        per_kind.setdefault(d.places[i].kind, []).append((float(dist[j]), d.places[i].place_id, int(i)))
    pool = [c for cands in per_kind.values() for c in sorted(cands)[:limit]]

    def key(c):
        near = c[0] <= PREFERRED_RADIUS_M
        return (not near, ranks[d.places[c[2]].kind] if near else 0, c[0], c[1])

    return [_with_distance(d.places[i], dm) for dm, _, i in sorted(pool, key=key)[:limit]]


# ---- parking --------------------------------------------------------------------------------

def parking_near(lat: float, lng: float, radius_m: float) -> list[ParkingLot]:
    """Public OSM parking lots within radius_m of the point, nearest first, each with distance_m."""
    d = _data()
    if not d.parking:
        return []
    dist = _haversine(lat, lng, d.parking_lat, d.parking_lng)
    hits = sorted((float(dist[i]), d.parking[i].parking_id, i) for i in np.nonzero(dist <= radius_m)[0])
    return [_with_distance(d.parking[i], dm) for dm, _, i in hits]


# ---- hazard zones ---------------------------------------------------------------------------

def zones_intersecting(geometry, hazard: str | None = None, kinds: Iterable[str] | None = None,
                       levels: Iterable[str] | None = None, sources: Iterable[str] | None = None,
                       envelope_only: bool = False) -> list[Zone]:
    """Zones touching a shapely geometry (lon/lat), ordered low, moderate, high, then zone_id.

    hazard: only zone kinds that count for it (HAZARD_ZONE_KINDS; none for hazards without zones);
    kinds, levels, sources: further filters. envelope_only compares bounding boxes only (fast map
    queries). ValueError for an unknown hazard.
    """
    hazard = check_hazard(hazard)
    wanted = set(kinds) if kinds is not None else None
    if hazard is not None:
        wanted = set(HAZARD_ZONE_KINDS.get(hazard, ())) & (wanted if wanted is not None else set(ZONE_KINDS))
    level_set = set(levels) if levels is not None else None
    source_set = set(sources) if sources is not None else None
    d = _data()
    if not d.zones:
        return []
    hits = d.zone_tree.query(geometry) if envelope_only else d.zone_tree.query(geometry, predicate="intersects")
    out = [z for z in (d.zones[i] for i in hits)
           if (wanted is None or z.kind in wanted) and (level_set is None or z.level in level_set)
           and (source_set is None or z.source in source_set)]
    return sorted(out, key=lambda z: (ZONE_LEVELS.index(z.level) if z.level in ZONE_LEVELS else 0, z.zone_id))


def zones_at(lat: float, lng: float, **filters) -> list[Zone]:
    """Zones containing the point (same filters as zones_intersecting)."""
    return zones_intersecting(Point(lng, lat), **filters)


def zones_along(coords: Sequence[tuple[float, float]], **filters) -> list[Zone]:
    """Zones a line of (lat, lng) points crosses (same filters as zones_intersecting)."""
    if len(coords) == 1:
        return zones_at(coords[0][0], coords[0][1], **filters)
    return zones_intersecting(LineString([(lng, lat) for lat, lng in coords]), **filters)


def zones_in_bbox(bbox: Sequence[float], **filters) -> list[Zone]:
    """Zones whose bounding box overlaps (west, south, east, north), for map views."""
    return zones_intersecting(box(*bbox), envelope_only=True, **filters)


def zone_footprint(kind: str):
    """The dissolved outline of every zone of a kind (shapely MultiPolygon), or None."""
    return _data().footprints.get(kind)
