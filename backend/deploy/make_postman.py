"""Write a Postman collection for every API endpoint, with working example requests.

    PYTHONPATH=backend .venv/bin/python backend/deploy/make_postman.py

Import backend/deploy/crimeradar.postman_collection.json in Postman (File > Import). The collection
variable `baseUrl` points at the live API; change it to http://localhost:8000 for a local server.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))
os.environ.setdefault("CRIMERADAR_OFFLINE", "1")

from app.main import app  # noqa: E402

LIVE = "https://crimeradar-0dvf.onrender.com"
PIKE, CAP_HILL, LUMEN, DOWNTOWN = (47.6097, -122.3422), (47.6192, -122.3202), (47.5952, -122.3316), (47.6062, -122.3321)
BODIES = {
    "/api/routes": {"from": {"lat": PIKE[0], "lng": PIKE[1]}, "to": {"lat": CAP_HILL[0], "lng": CAP_HILL[1]},
                    "mode": "walk", "lens": "walk", "leaveAt": "now", "preference": "balanced"},
    "/api/routes/timeline": {"from": {"lat": PIKE[0], "lng": PIKE[1]}, "to": {"lat": CAP_HILL[0], "lng": CAP_HILL[1]},
                             "hours": 6, "stepMinutes": 30},
    "/api/parking": {"near": {"lat": LUMEN[0], "lng": LUMEN[1]}, "arriveAt": "now", "stayMinutes": 120},
    "/api/assistant": {"message": "Is it safe to walk from Pike Place to Capitol Hill at 10pm?"},
    "/api/alerts/active": {"lat": DOWNTOWN[0], "lng": DOWNTOWN[1]},
    "/api/outlook": {"lat": 47.58, "lng": -122.33},
    "/api/safe-places/nearest": {"lat": DOWNTOWN[0], "lng": DOWNTOWN[1], "hazard": "earthquake", "limit": 5},
    "/api/safe-areas": {"lat": 47.58, "lng": -122.33, "hazard": "tsunami", "limit": 5},
    "/api/hazard/classify": {"text": "Strong shaking felt downtown, buildings damaged"},
    "/api/simulate": {"hazard": "earthquake", "origin": {"lat": DOWNTOWN[0], "lng": DOWNTOWN[1]},
                      "event": {"lat": 47.6, "lng": -122.335, "size": 6.8}, "mode": "walk"},
}
QUERIES = {
    "/api/risk/heatmap": {"lens": "walk", "dayType": "weekend", "hour": "21", "minLevel": "elevated"},
    "/api/alerts": {"bbox": "-122.46,47.48,-122.22,47.75"},
    "/api/safe-places": {"bbox": "-122.36,47.59,-122.30,47.63"},
    "/api/hazard-zones": {"bbox": "-122.36,47.57,-122.30,47.61", "hazard": "flood"},
    "/api/hazard-grid": {"hazard": "flood", "level": "high", "factors": "false"},
    "/api/outlook/areas": {"bbox": "-122.46,47.48,-122.22,47.75"},
}


def main() -> None:
    spec = app.openapi()
    folders: dict[str, list] = {}
    for path, methods in sorted(spec["paths"].items()):
        for method, op in methods.items():
            tag = (op.get("tags") or ["other"])[0]
            query = QUERIES.get(path, {})
            url = {"raw": "{{baseUrl}}" + path + ("?" + "&".join(f"{k}={v}" for k, v in query.items()) if query else ""),
                   "host": ["{{baseUrl}}"], "path": [p for p in path.split("/") if p],
                   "query": [{"key": k, "value": v} for k, v in query.items()]}
            req = {"method": method.upper(), "url": url, "description": (op.get("description") or op.get("summary") or "").strip()}
            if method == "post":
                req["header"] = [{"key": "Content-Type", "value": "application/json"}]
                req["body"] = {"mode": "raw", "raw": json.dumps(BODIES.get(path, {}), indent=2)}
            folders.setdefault(tag, []).append({"name": f"{method.upper()} {path}", "request": req})
    collection = {
        "info": {"name": "CrimeRadar API", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
                 "description": "Every CrimeRadar endpoint with a working example. Free server: the first request after "
                                "15 idle minutes takes about a minute while it wakes up."},
        "variable": [{"key": "baseUrl", "value": LIVE}],
        "item": [{"name": tag, "item": items} for tag, items in folders.items()],
    }
    out = Path(__file__).with_name("crimeradar.postman_collection.json")
    out.write_text(json.dumps(collection, indent=1) + "\n")
    print(f"wrote {out.relative_to(REPO)}: {sum(len(v) for v in folders.values())} requests in {len(folders)} folders")


if __name__ == "__main__":
    main()
