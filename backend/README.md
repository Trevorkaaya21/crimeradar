# Backend (team member B)

The scoring API: route options, trade-offs, parking search, and the AI trip assistant with its
number checker. Planned stack: FastAPI, pytest, Docker, hosted on Render's free tier.

## Data you get from the pipeline

Run `make refresh` from the repo root (or download the `crimeradar-data` artifact from the latest
"Daily data refresh" run), then read the Parquet files in `data/exports/app/`.
Their columns are listed in [docs/data-contract.md](../docs/data-contract.md).

## Alerts and hazard classifier

Official alerts and survival mode for a location, and a classifier for emergency text that has no
official code. No database: alerts live in memory in the API process.

| Method | Path | What it returns |
| --- | --- | --- |
| POST | `/api/alerts/active` | Body `{"lat": .., "lng": ..}`: alerts covering the point (most severe first), Seattle Fire incidents within 1 km in the last 2 hours, `survival` and `topHazard` |
| GET | `/api/alerts?bbox=west,south,east,north` | Active alerts in the box as GeoJSON (polygons, or epicenter points for earthquakes) |
| GET | `/api/alerts/status` | Per feed: last attempt, last success, last error, items in the last fetch, active and stored counts |
| POST | `/api/hazard/classify` | Body `{"text": ".."}`: hazard, confidence, CAP severity and which layer decided (`model`, `rules` or `abstain`) |
| GET | `/api/hazard/model` | Model version, training date, threshold and test metrics |

The point query is a POST so coordinates never appear in a URL or the access log. Request text sent
to the classifier is never logged or stored.

**How it runs.** Starting the app (`.venv/bin/uvicorn --app-dir backend app.main:app`) starts a
background refresher: USGS every minute, NWS every 2 minutes, Seattle Fire every 5 minutes and IPAWS
every hour; a failing feed backs off up to 30 minutes and shows its error in `/api/alerts/status`.
After each successful fetch the store is saved to `data/backend/alerts_snapshot.json`, and the next
start loads it, so a restart has alerts before the first fetch finishes. With `CRIMERADAR_OFFLINE=1`
(set in every test) the refresher never starts and nothing calls the network. To fetch everything
once and write the snapshot: `PYTHONPATH=backend .venv/bin/python -m app.alerts_store`.

Survival mode is on when an alert covering the point is Severe or Extreme, Immediate or Expected,
and a real (Actual) message. Each alert's hazard comes from its EAS/SAME code or NWS event name
(`app/hazard_taxonomy.py`); only alerts without a usable code fall back to the classifier, and only
when it is at least 50% confident.

**Sources** (free, no keys; requests send only the project User-Agent):

- National Weather Service API, `api.weather.gov` (active alerts for WA, plus zone shapes). US
  government work, public domain.
- USGS earthquake feed, M2.5+ in the past day. Public domain; credit the U.S. Geological Survey.
- FEMA OpenFEMA `IpawsArchivedAlerts` (alerts sent through IPAWS, archived with a delay). "This
  product uses the Federal Emergency Management Agency's OpenFEMA API, but is not endorsed by FEMA."
- Seattle Fire Real-Time 911 Dispatch (`data.seattle.gov`, dataset `kzjm-xkqj`), City of Seattle
  open data. Medical, test and admin calls are never shown.

**The classifier model.** `ml/hazard/output/hazard_model.joblib` (about 65 MB) is git-ignored. Put a
trained copy there, point `HAZARD_MODEL_PATH` at one, or set `HAZARD_MODEL_URL` to have the API
download it on first use (never in offline mode). Without it the hazard endpoints answer 503 and
uncoded alerts get hazard `other`. Loading it takes a few seconds and a few hundred MB of memory.
What it was trained on, how well it does and where it fails: [ml/hazard/MODEL_CARD.md](ml/hazard/MODEL_CARD.md).

**Retraining**, from the repo root (needs the root requirements for pandas; about 60,000 messages):

```bash
SSL_CERT_FILE=$(.venv/bin/python -m certifi) .venv/bin/python backend/ml/hazard/fetch_ipaws.py  # to data/ipaws/
.venv/bin/python backend/ml/hazard/train_hazard_model.py  # writes ml/hazard/output/
```

Commit the new `metrics.json` with any change to the model; never commit the `.joblib`. Load the model
with the same scikit-learn version it was trained with (see `metrics.json`).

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
