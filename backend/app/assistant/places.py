"""Turn place names into coordinates: a small offline gazetteer first (landmarks + the police
neighborhoods in the crime data), then Photon (free OpenStreetMap geocoder) limited to Seattle.

Only the place NAME the person typed is sent to Photon, never their location.
"""

from __future__ import annotations

import csv
import difflib
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import duckdb
import httpx

from .. import config
from ..geo import SEATTLE, in_seattle

CSV = Path(__file__).with_name("seattle_places.csv")
ALIASES = {
    "downtown": "Downtown Commercial", "pike place": "Pike Place Market", "pike market": "Pike Place Market",
    "the market": "Pike Place Market", "uw": "University of Washington", "udub": "University of Washington",
    "u district": "University", "university district": "University", "cap hill": "Capitol Hill",
    "slu": "Slu/Cascade", "south lake union": "Slu/Cascade", "id": "Chinatown/International District",
    "international district": "Chinatown/International District", "chinatown": "Chinatown/International District",
    "stadiums": "Lumen Field", "the needle": "Space Needle", "library": "Seattle Central Library",
    "northeastern": "Northeastern University Seattle", "neu": "Northeastern University Seattle",
    "the zoo": "Woodland Park Zoo", "zoo": "Woodland Park Zoo", "mopop": "Museum of Pop Culture",
}


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lng: float
    source: str  # gazetteer | neighborhood | photon


def _norm(text: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", text.lower().replace("&", " and "))
    text = re.sub(r"\b(the|seattle|wa|washington)\b", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def gazetteer() -> dict[str, Place]:
    """Named places: the curated list plus the neighborhoods in the crime data. Rebuilt when the data file changes
    (a cold start without data used to leave neighborhood names unknown until a restart)."""
    incidents = config.app_exports() / "incidents.parquet"
    return _gazetteer(incidents.stat().st_mtime if incidents.exists() else 0.0)


@lru_cache(maxsize=2)
def _gazetteer(_data_mtime: float) -> dict[str, Place]:
    places: dict[str, Place] = {}
    with CSV.open() as f:
        for row in csv.DictReader(f):
            places[_norm(row["name"])] = Place(row["name"], float(row["lat"]), float(row["lng"]), "gazetteer")
    incidents = config.app_exports() / "incidents.parquet"
    if incidents.exists():
        rows = duckdb.sql(f"""
            select neighborhood, median(latitude), median(longitude) from read_parquet('{incidents}')
            where has_location and neighborhood is not null and neighborhood not in ('UNKNOWN', 'FK ERROR')
            group by 1 having count(*) >= 50""").fetchall()
        for name, lat, lng in rows:
            pretty = name.title().replace("Slu/", "SLU/")
            for part in {name, *name.split("/")}:
                key = _norm(part)
                places.setdefault(key, Place(pretty, float(lat), float(lng), "neighborhood"))
    return places


gazetteer.cache_clear = _gazetteer.cache_clear  # type: ignore[attr-defined]  (tests reset it)


def lookup_local(name: str) -> Place | None:
    key = _norm(name)
    if not key:
        return None
    alias = ALIASES.get(key) or ALIASES.get(name.strip().lower())
    places = gazetteer()
    if alias:
        key = _norm(alias)
    if key in places:
        return places[key]
    for k, p in places.items():  # "capitol hill station" -> "capitol hill"
        if len(k) >= 4 and len(key) >= 4 and (key.startswith(k + " ") or k.startswith(key + " ")):
            return p
    match = difflib.get_close_matches(key, places.keys(), n=1, cutoff=0.82)
    return places[match[0]] if match else None


def lookup(name: str, client: httpx.Client | None = None) -> Place | None:
    local = lookup_local(name)
    if local or config.offline():
        return local
    params = {"q": f"{name}, Seattle", "limit": 1,
              "bbox": f"{SEATTLE['west']},{SEATTLE['south']},{SEATTLE['east']},{SEATTLE['north']}"}
    try:
        if client is not None:
            r = client.get(f"{config.PHOTON_URL}/api/", params=params)
        else:
            # A client of our own is closed after the call (one was leaked, with its sockets, on every lookup).
            with httpx.Client(timeout=8.0, headers={"User-Agent": config.USER_AGENT}) as own:
                r = own.get(f"{config.PHOTON_URL}/api/", params=params)
        feats = r.json().get("features", []) if r.status_code == 200 else []
    except (httpx.HTTPError, ValueError):
        return None
    for feat in feats:
        lng, lat = feat["geometry"]["coordinates"]
        if in_seattle(lat, lng):
            props = feat.get("properties", {})
            return Place(props.get("name") or name.title(), lat, lng, "photon")
    return None
