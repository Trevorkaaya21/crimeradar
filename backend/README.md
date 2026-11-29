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

## Local routing

The app calls free routing servers: OSRM for the fastest route and alternatives, Valhalla for the
"safer detour" that avoids the riskiest blocks. The public FOSSGIS servers are fine for a few
requests; for heavy use (the trip simulation) run them locally with Docker, on a Seattle
OpenStreetMap extract from [BBBike](https://download.bbbike.org/osm/bbbike/Seattle/) (about 70 MB,
updated weekly; data © OpenStreetMap contributors, ODbL). Everything lands in `data/routing/`,
which is git-ignored.

```bash
./backend/routing/fetch_osm.sh                               # once: download the extract
docker compose -f backend/routing/docker-compose.yml up -d   # first start builds the graphs (~3 min)
export OSRM_URL=http://localhost:5050 VALHALLA_URL=http://localhost:8002
docker compose -f backend/routing/docker-compose.yml down    # stop
```

This starts OSRM with the foot and bicycle profiles behind one nginx address that keeps the public
server's paths (`/routed-foot/...`, `/routed-bike/...`), and Valhalla on port 8002. It uses about
1.2 GB of memory (graph builds peak higher). To use a Geofabrik extract instead, set `SEATTLE_PBF_URL` (a Washington extract
works but is bigger and slower to build). Run `./backend/routing/fetch_osm.sh --refresh` and
delete `data/routing/osrm-*` and `data/routing/valhalla/valhalla_tiles*` to rebuild with new map data.

## 1,000-trip simulation

`backend/eval/trip_simulation.py` checks that the route scoring actually helps. It samples 1,000
synthetic trips between Seattle blocks with regular report activity (80% walking 0.5 to 3 km, 20%
cycling 1 to 5 km, all hours, weekdays and weekends), runs the real `plan_trip` on each (balanced,
walk lens), and then:

- **Backtest:** rebuilds the risk model from data before the analysis window start
  (`RiskModel(history_end=...)`), plans the same trips with it, and counts the walk-lens crimes that
  actually happened in the next 12 months within 60 m of each route, on the same kind of day and
  within an hour of when the traveller passes. Recommended vs fastest, with bootstrap intervals.
- **Fairness:** which neighborhoods recommended routes avoid, whether detours concentrate on a few,
  and whether trips from high-crime neighborhoods pay more extra minutes.

```bash
export CRIMERADAR_DATA_DIR=/path/to/data OSRM_URL=http://localhost:5050 VALHALLA_URL=http://localhost:8002
.venv/bin/python backend/eval/trip_simulation.py --trips 1000 --seed 42 --workers 8   # ~20 s locally
```

The same seed gives the same trips and results. Outputs go to `backend/eval/output/`: `summary.json`,
`RESULTS.md` (findings, method and limitations), `trips.csv`, `sample.csv` and four slide charts
(1920x1080 PNG and SVG). Without local servers it falls back to the public ones, throttled to one
request per second on one worker (about an hour), and runs without the safer detour if Valhalla
does not answer.

**Latest results** (seed 42, local OSRM and Valhalla, data to Nov 2026;
[full write-up](eval/output/RESULTS.md)):

- The recommendation changed on **30%** of trips. Crime exposure fell **12%** per trip on average
  (**40%** when the route changed) for **0.5** extra minutes per trip (**1.6** when it changed, at most 5).
- **Backtest:** where the pre-November-2025 model changed the route, the recommended route passed
  **36% fewer** real walker crimes over the following year (0.99 vs 1.54 per trip; 95% CI 22% to 48%
  fewer). Predicted exposure and actual future crimes correlate well (Spearman 0.57).
- **Fairness:** detours move little route length (46 km of about 2,500) and spread over many
  neighborhoods, and trips from high-crime neighborhoods pay no more time. But they keep more of their
  risk: 79% of their high-risk trips stay high-risk after the recommendation, against 25% to 36%
  elsewhere, and several of the most avoided neighborhoods are in South Seattle and the
  Chinatown/International District.
- Limits: redacted locations (about 40% of walk-lens reports), reporting delays, the ~220 m grid,
  and synthetic travellers.

## Hosting on Hugging Face Spaces (free)

The API runs as a Docker Space (free CPU tier: 2 vCPU, 16 GB RAM; it sleeps after about two days
without visitors and wakes in about a minute). The image carries a snapshot of the public data and the
trained classifier, so it needs no database and no build-time downloads.

```bash
make refresh                                            # fresh crime data
.venv/bin/python backend/scripts/build_safe_places.py   # safe places + parking
.venv/bin/python backend/scripts/build_hazard_zones.py  # hazard zones
.venv/bin/pip install huggingface_hub
.venv/bin/hf auth login                                 # once, with your own Hugging Face token
.venv/bin/python backend/deploy/build_space.py --upload --space <hf-user>/crimeradar-api
```

Test the same image locally first: `cd data/space-bundle && docker build -t crimeradar-space . &&
docker run -p 7860:7860 crimeradar-space`, then open http://localhost:7860/docs. The hosted assistant
uses the template writer (`ASSISTANT_LLM=off`): a 4B model on 2 shared CPUs is too slow for a demo.
