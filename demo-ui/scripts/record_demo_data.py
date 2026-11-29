"""Record saved answers from the live API for the offline demo mode (public/demo-data/).

    python3 demo-ui/scripts/record_demo_data.py [api-url]

The demo UI serves these when the API can't be reached (venue wifi, a sleeping free server) or when
the page is opened with ?demo=1. Re-record before a showcase so the saved answers use recent data.
"""

from __future__ import annotations

import json
import ssl
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "https://crimeradar-0dvf.onrender.com").rstrip("/")
OUT = Path(__file__).resolve().parents[1] / "public" / "demo-data"
try:
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CTX = ssl.create_default_context()

PIKE, CAP_HILL = {"lat": 47.6097, "lng": -122.3422}, {"lat": 47.6192, "lng": -122.3202}
LUMEN, DOWNTOWN = {"lat": 47.5952, "lng": -122.3316}, {"lat": 47.6062, "lng": -122.3321}
SEATTLE = "-122.46,47.48,-122.22,47.75"
CORE = "-122.37,47.58,-122.29,47.64"
TRIP = {"from": PIKE, "to": CAP_HILL, "mode": "walk", "lens": "walk", "leaveAt": "now", "preference": "balanced"}


def call(path: str, body=None):
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(),
                                 method="GET" if body is None else "POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "crimeradar-demo-recorder"})
    with urllib.request.urlopen(req, timeout=120, context=CTX) as r:
        return json.load(r)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    saved = {
        "risk_meta": call("/api/risk/meta"),
        "data_status": call("/api/data/status"),
        "routes": call("/api/routes", TRIP),
        "timeline": call("/api/routes/timeline", {**TRIP, "hours": 6, "stepMinutes": 30}),
        "parking": call("/api/parking", {"near": LUMEN, "arriveAt": "now", "stayMinutes": 120}),
        "assistant_status": call("/api/assistant/status"),
        "assistant_route": call("/api/assistant", {"message": "Is it safe to walk from Pike Place to Capitol Hill at 10pm?"}),
        "assistant_area": call("/api/assistant", {"message": "How is Pioneer Square at night?"}),
        "assistant_parking": call("/api/assistant", {"message": "Where should I park near Lumen Field at 6pm?"}),
        "alerts_active": call("/api/alerts/active", DOWNTOWN),
        "alerts_areas": call(f"/api/alerts?bbox={SEATTLE}"),
        "alerts_status": call("/api/alerts/status"),
        "hazards": call("/api/hazards"),
        "safe_places": call(f"/api/safe-places?bbox={CORE}"),
        "hazard_zones": call(f"/api/hazard-zones?bbox={CORE}"),
        "outlook": call("/api/outlook", DOWNTOWN),
        "sim_presets": call("/api/simulate/presets"),
    }
    for lens in ("walk", "park", "home"):
        saved[f"heatmap_{lens}"] = call(f"/api/risk/heatmap?lens={lens}&dayType=weekend&hour=21&minLevel=elevated")
    for hazard in ("earthquake", "tsunami", "flood", "conflict", "wildfire", "hazmat", "storm"):
        saved[f"nearest_{hazard}"] = call("/api/safe-places/nearest", {**DOWNTOWN, "hazard": hazard, "limit": 5})
    for hazard in ("tsunami", "flood", "earthquake", "volcano"):
        saved[f"hazard_grid_{hazard}"] = call(f"/api/hazard-grid?hazard={hazard}&level=high&factors=false")
        saved[f"safe_areas_{hazard}"] = call("/api/safe-areas", {**DOWNTOWN, "hazard": hazard, "limit": 5})
    for preset in saved["sim_presets"]["presets"]:
        body = preset.get("request") or preset.get("body")
        saved[f"sim_{body['hazard']}"] = call("/api/simulate", body)
    for name, data in saved.items():
        (OUT / f"{name}.json").write_text(json.dumps(data, separators=(",", ":")))
    index = {"recordedAt": datetime.now(timezone.utc).isoformat(timespec="minutes"), "api": BASE,
             "dataAsOf": saved["data_status"].get("dataAsOf"), "files": sorted(saved)}
    (OUT / "index.json").write_text(json.dumps(index, indent=1))
    size = sum(p.stat().st_size for p in OUT.iterdir()) / 1e6
    print(f"saved {len(saved)} answers ({size:.1f} MB) to {OUT}")


if __name__ == "__main__":
    main()
