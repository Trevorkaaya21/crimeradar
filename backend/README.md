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
