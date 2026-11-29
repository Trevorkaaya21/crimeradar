"""Demo presets, per-hazard input specs and the shareable scenario fragment for the simulator page.

The share link keeps the whole scenario in the URL fragment (`#h=tsunami&o=47.5868,-122.34&...`).
Browsers never send a fragment to a server, so a link replays a scenario while the server stores
nothing and never sees the shared coordinates in a URL. Keys:

    h hazard · o origin "lat,lng" · e event "lat,lng" · s size · m mode (walk | drive)
    wd, wk wind from (deg) and speed (km/h), wind hazards only · sc tsunami scenario · d flood depth (m)
"""

from __future__ import annotations

from urllib.parse import urlencode

WIND_HAZARDS = {"wildfire", "hazmat", "storm", "air_quality", "volcano"}


def _radius(label: str, lo: float, hi: float, step: float, default: float) -> dict:
    return {"label": label, "min": lo, "max": hi, "step": step, "default": default, "unit": "m"}


# Slider ranges for the page (the API itself accepts 50 m to 50 km, and M3 to M9.5).
HAZARD_SPECS: list[dict] = [
    {"key": "earthquake", "label": "Earthquake", "short": "Quake",
     "size": {"label": "Magnitude", "min": 4, "max": 9, "step": 0.1, "default": 6.8, "unit": "magnitude"}},
    {"key": "tsunami", "label": "Tsunami", "short": "Tsunami", "size": _radius("Wave reach", 2000, 30000, 500, 15000),
     "scenarios": ["cascadia", "seattle_fault"]},
    {"key": "flood", "label": "Flood", "short": "Flood", "size": _radius("Flood reach", 500, 8000, 250, 3000),
     "depthM": {"min": 1, "max": 10, "step": 0.5, "default": 3}},
    {"key": "wildfire", "label": "Wildfire", "short": "Fire", "size": _radius("Starting fire size", 100, 2000, 50, 400)},
    {"key": "hazmat", "label": "Chemical leak", "short": "Hazmat", "size": _radius("Isolation radius", 100, 1500, 50, 400)},
    {"key": "conflict", "label": "Air raid / attack", "short": "Air raid",
     "size": _radius("Target radius", 200, 3000, 50, 800)},
    {"key": "storm", "label": "Severe storm", "short": "Storm", "size": _radius("Storm size", 300, 5000, 100, 1500)},
    {"key": "heat", "label": "Extreme heat", "short": "Heat", "size": _radius("Heat area", 2000, 15000, 500, 6000)},
    {"key": "winter", "label": "Winter storm", "short": "Winter", "size": _radius("Storm area", 2000, 15000, 500, 5000)},
    {"key": "air_quality", "label": "Smoke / air quality", "short": "Smoke",
     "size": _radius("Smoke source size", 1000, 10000, 250, 4000)},
    {"key": "volcano", "label": "Volcano", "short": "Volcano", "size": _radius("Blast radius", 500, 8000, 250, 3000)},
    {"key": "crime", "label": "Police incident", "short": "Police", "size": _radius("Cordon radius", 100, 1500, 50, 300)},
    {"key": "other", "label": "Other emergency", "short": "Other", "size": _radius("Incident radius", 200, 5000, 100, 1000)},
]
for _spec in HAZARD_SPECS:
    _spec["wind"] = _spec["key"] in WIND_HAZARDS
    if _spec["wind"]:
        _spec["windDefault"] = {"windDeg": 225, "windKmh": 20}


def _preset(pid: str, title: str, blurb: str, hazard: str, origin: tuple[float, float], event: tuple[float, float],
            size: float, mode: str = "walk", **params) -> dict:
    body = {"hazard": hazard, "origin": {"lat": origin[0], "lng": origin[1]},
            "event": {"lat": event[0], "lng": event[1], "size": size}, "mode": mode}
    if params:
        body["event"]["params"] = params
    return {"id": pid, "title": title, "blurb": blurb, "request": body,
            "hash": share_hash(hazard, origin, event, size, params, mode)}


def _fix(n: float) -> str:
    """Like the page's toFixed(5) without trailing zeros."""
    return f"{n:.5f}".rstrip("0").rstrip(".")


def _num(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else repr(float(n))


def share_hash(hazard: str, origin: tuple[float, float], event: tuple[float, float], size: float,
               params: dict, mode: str) -> str:
    """The URL fragment (without '#') that replays this scenario on the simulator page."""
    q = {"h": hazard, "o": f"{_fix(origin[0])},{_fix(origin[1])}", "e": f"{_fix(event[0])},{_fix(event[1])}",
         "s": _num(size), "m": mode}
    if hazard in WIND_HAZARDS:
        q["wd"] = str(round(params.get("windDeg", 225)))
        q["wk"] = str(round(params.get("windKmh", 20)))
    if hazard == "tsunami":
        q["sc"] = params.get("scenario") or "cascadia"
    if hazard == "flood":
        q["d"] = _num(params.get("depthM", 3))
    return urlencode(q, safe=",")


PRESETS: list[dict] = [
    _preset("quake", "M6.8 Seattle Fault earthquake", "Strong shaking under SODO; you are downtown.",
            "earthquake", (47.6062, -122.3321), (47.588, -122.345), 6.8),
    _preset("tsunami", "Tsunami after a Cascadia quake", "Waves reach Elliott Bay; you are by the water in SODO.",
            "tsunami", (47.5868, -122.3400), (47.6050, -122.3750), 15000, scenario="cascadia"),
    _preset("fire", "Wildfire at Discovery Park", "A wind-driven fire and smoke; you are in Magnolia.",
            "wildfire", (47.6500, -122.3990), (47.6575, -122.4150), 400, windDeg=260, windKmh=30),
    _preset("hazmat", "Chemical leak in SODO", "A toxic plume drifts north-east toward the stadiums.",
            "hazmat", (47.5925, -122.3290), (47.5800, -122.3350), 400, windDeg=200, windKmh=15),
    _preset("raid", "Air raid downtown", "Sirens over Westlake; get underground fast.",
            "conflict", (47.6080, -122.3400), (47.6110, -122.3375), 800),
    _preset("flood", "Duwamish River flood", "The river rises 4 m; you are in Georgetown.",
            "flood", (47.5450, -122.3200), (47.5350, -122.3150), 3000, depthM=4),
]
