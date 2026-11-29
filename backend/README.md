# Backend (team member B)

The scoring API: route options, trade-offs, parking search, and the AI trip assistant with its
number checker. Planned stack: FastAPI, pytest, Docker, hosted on Render's free tier.

## Data you get from the pipeline

Run `make refresh` from the repo root (or download the `crimeradar-data` artifact from the latest
"Daily data refresh" run), then read the Parquet files in `data/exports/app/`.
Their columns are listed in [docs/data-contract.md](../docs/data-contract.md).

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
