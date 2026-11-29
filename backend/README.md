# Backend (team member B)

The scoring API: route options, trade-offs, parking search, and the AI trip assistant with its
number checker. Planned stack: FastAPI, pytest, Docker, hosted on Render's free tier.

## Data you get from the pipeline

Run `make refresh` from the repo root (or download the `crimeradar-data` artifact from the latest
"Daily data refresh" run), then read the Parquet files in `data/exports/app/`.
Their columns are listed in [docs/data-contract.md](../docs/data-contract.md).

## Safe places, hazard zones and parking data

Survival mode and the scoring API read four files that the backend builds itself into
`data/backend/` (`config.backend_data()`, git-ignored, never committed). `app/geodata.py` loads them
once, reloads them when they change, and holds the query helpers (places near a point or in a box,
nearest suitable places for a hazard, parking near a point, hazard zones at a point, along a line or
in a box, zone footprints). Its docstring is the file contract: columns, CRS (WGS84 lon/lat) and the
rules below.

### Build

Both scripts need the network (free public services, no keys); tests never do.

```bash
export CRIMERADAR_DATA_DIR=$PWD/data            # or wherever the shared data folder is
.venv/bin/python backend/scripts/build_safe_places.py    # ~1 min: safe places + parking
.venv/bin/python backend/scripts/build_hazard_zones.py   # ~2 min: hazard zones + footprints
```

| File | What | Built by |
| --- | --- | --- |
| `safe_places.parquet` | shelters, hubs, hospitals, police, fire stations, community centres, underground stations, ... (points) | `build_safe_places.py` |
| `parking.parquet` | public OSM parking lots: name, parking type, capacity, fee, access (points; areas as centers) | `build_safe_places.py` |
| `hazard_zones.parquet` | official hazard-zone polygons (GeoParquet, WKB MultiPolygon, ~2 m simplified) | `build_hazard_zones.py` |
| `hazard_zone_footprints.parquet` | one dissolved outline per zone kind (~10 m) | `build_hazard_zones.py` |
| `sources.json` | every source with its licence, attribution, status, count and fetch time | both |

When a source fails, the script keeps that source's rows from the previous build and exits with code 2.
Overpass mirrors are tried in order (`--overpass-url` overrides them); `--bbox` builds another area.

### Rules

- OSM tags: hospitals without an emergency department, private or military places, bus, picnic and
  weather shelters, and non-public bunkers are skipped. Underground stations are rail stations with
  `station=subway`, `location=underground`, a negative `level` (not `layer`) or a name in
  `scripts/underground_stations.csv`; monorail and funicular stations never count.
- `social_shelter` (homeless and supportive housing) is never offered as a disaster refuge: it is
  shown only when asked for by name.
- An OSM place is hidden when an official place of the same kind (assembly points and emergency hubs
  count as one) is within 150 m.
- Nearest places: within 2 km the hazard's better-ranked kinds win (`HAZARD_PLACE_KINDS`), then
  distance; further places follow by distance. Distances are straight-line.
- Parking: `amenity=parking` with `parking` = surface, multi-storey, underground or untagged; lots with
  `access=private` or `access=no` are skipped.

### Endpoints

| Method and path | What |
| --- | --- |
| `GET /api/hazards` | hazard keys, labels and suitable place kinds, best first |
| `GET /api/safe-places?bbox=w,s,e,n&kinds=` | GeoJSON points in the box (at most 2000, closest to the center first) |
| `POST /api/safe-places/nearest` | body `{"lat", "lng", "hazard", "kinds", "limit"}`; `Cache-Control: no-store`, so the location never appears in a URL or a cache |
| `GET /api/hazard-zones?bbox=&hazard=&kind=` | simplified (~5 m) zone polygons as GeoJSON, low to high level |

Every response carries `attribution` (one display line) and `sources` (licence per source). The two
data endpoints answer 503 until the files are built.

### Sources, licences and required attribution

| Data | Source | Licence | Attribution to show |
| --- | --- | --- | --- |
| Safe places, parking | OpenStreetMap via the Overpass API | ODbL 1.0 | "© OpenStreetMap contributors" with a link to openstreetmap.org/copyright, wherever places or parking are shown |
| Emergency hubs, fire stations, police precincts, hospitals, community centres | City of Seattle open GIS (ArcGIS) | City of Seattle Open Data Policy, as is | "City of Seattle Open Data" |
| Tsunami inundation (Seattle Fault M7.5, Cascadia M9 L1) | Washington Geological Survey (WA DNR), published by the City of Seattle | public data, as is | "Washington Geological Survey (WA DNR), via City of Seattle Open Data" |
| Liquefaction, known and potential landslides, steep slopes, flood-prone areas | City of Seattle Environmentally Critical Areas | City of Seattle Open Data Policy, as is | "City of Seattle Open Data" |
| 1 % and 0.2 % annual-chance flood zones | FEMA National Flood Hazard Layer | US public domain | "FEMA National Flood Hazard Layer" |
| Mount Rainier lahar and post-lahar sediment zones | USGS, compiled by the Washington Geological Survey, published by the City of Seattle | US public domain / public data | "USGS and Washington Geological Survey, via City of Seattle Open Data" |

Hazard zones are for preparedness, not official warnings; the app must say so and point to official
alerts and evacuation routes.
