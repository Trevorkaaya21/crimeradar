"""Hazard outlook feeds: what each free source is and how to fetch it. No storage and no rules here:
outlook_sources.py parses and applies the rules, outlook_store.py keeps the result in memory.

Every source is free and keyless; requests send only the project User-Agent. Each fetcher is async,
takes an httpx.AsyncClient (tests pass one with a mock transport), the region box and the current
time, and returns (items, note) where note is a one-line summary for /api/outlook/sources.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta

from . import outlook_sources as osrc

PUBLIC_DOMAIN = "US federal government data (public domain)"

# key -> name, url, licence, attribution (shown in /api/outlook/sources and with every item).
SOURCES: dict[str, dict[str, str]] = {
    "nasa-eonet": {"name": "NASA EONET natural events", "url": "https://eonet.gsfc.nasa.gov/api/v3/events",
                   "license": "NASA open data, no restrictions on use (event sources keep their own terms)",
                   "attribution": "NASA Earth Observatory Natural Event Tracker (EONET)"},
    "gdacs": {"name": "GDACS disaster alerts", "url": "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH",
              "license": "Free public alert information; credit GDACS (European Commission JRC and UN OCHA)",
              "attribution": "Global Disaster Alert and Coordination System (GDACS)"},
    "tsunami-gov": {"name": "NOAA tsunami.gov (National Tsunami Warning Center)",
                    "url": "https://www.tsunami.gov/events/xml/PAAQAtom.xml", "license": PUBLIC_DOMAIN,
                    "attribution": "NOAA / National Weather Service"},
    "nws": {"name": "NWS watches and future alerts", "url": "https://api.weather.gov/alerts/active",
            "license": PUBLIC_DOMAIN, "attribution": "NOAA / National Weather Service"},
    "nwps": {"name": "NWS river forecasts (National Water Prediction Service)",
             "url": "https://api.water.noaa.gov/nwps/v1/gauges", "license": PUBLIC_DOMAIN + "; gauge observations from USGS",
             "attribution": "NOAA / NWS National Water Prediction Service, USGS"},
    "noaa-spc": {"name": "NOAA SPC convective outlooks", "url": "https://www.spc.noaa.gov/products/outlook/",
                 "license": PUBLIC_DOMAIN, "attribution": "NOAA Storm Prediction Center"},
    "noaa-wpc-ero": {"name": "NOAA WPC excessive rainfall outlooks",
                     "url": "https://mapservices.weather.noaa.gov/vector/rest/services/hazards/wpc_precip_hazards/MapServer",
                     "license": PUBLIC_DOMAIN, "attribution": "NOAA Weather Prediction Center"},
    "open-meteo": {"name": "Open-Meteo weather forecast", "url": "https://api.open-meteo.com/v1/forecast",
                   "license": "Data CC BY 4.0; the free API is for non-commercial use only (the server is open "
                              "source, AGPL-3.0, and can be self-hosted)",
                   "attribution": "Weather data by Open-Meteo.com (https://open-meteo.com/), CC BY 4.0"},
    "open-meteo-air": {"name": "Open-Meteo air-quality forecast (CAMS)",
                       "url": "https://air-quality-api.open-meteo.com/v1/air-quality",
                       "license": "Data CC BY 4.0; the free API is for non-commercial use only; contains modified "
                                  "Copernicus Atmosphere Monitoring Service information",
                       "attribution": "Air quality by Open-Meteo.com (https://open-meteo.com/), CC BY 4.0; "
                                      "Copernicus Atmosphere Monitoring Service"},
    "usgs-quakes": {"name": "USGS earthquakes (recent activity, no forecast)",
                    "url": "https://earthquake.usgs.gov/fdsnws/event/1/query", "license": PUBLIC_DOMAIN,
                    "attribution": "U.S. Geological Survey"},
}

# Seconds between fetches. Official warnings change fastest; model forecasts update a few times a day.
INTERVALS = {
    "tsunami-gov": 300, "nws": 600, "usgs-quakes": 900, "nwps": 1800, "nasa-eonet": 1800, "gdacs": 1800,
    "noaa-spc": 1800, "noaa-wpc-ero": 3600, "open-meteo": 3600, "open-meteo-air": 3600,
}

NEAR_DEG = 0.25           # ERO query margin around the region
ZONE_CACHE_S = 86_400     # NWS zone lists and zone shapes are refetched after a day


async def get(client, url: str, params: dict | None = None, accept: str = "application/json",
              timeout: float | None = None):
    kwargs = {"params": params, "headers": {"Accept": accept}}
    if timeout:
        kwargs["timeout"] = timeout
    response = await client.get(url, **kwargs)
    response.raise_for_status()
    return response


async def get_json(client, url: str, params: dict | None = None, accept: str = "application/json",
                   timeout: float | None = None):
    return (await get(client, url, params, accept, timeout)).json()


def sample_boxes(bbox, n: int = 3) -> list[tuple]:
    w, s, e, nn = bbox
    dx, dy = (e - w) / n, (nn - s) / n
    return [(w + i * dx, s + j * dy, w + (i + 1) * dx, s + (j + 1) * dy) for j in range(n) for i in range(n)]


# ---- fetchers -------------------------------------------------------------------------------

async def fetch_eonet(client, bbox, now: datetime):
    w, s, e, n = bbox
    m = 3.5  # degrees: volcanoes up to ~350 km away matter (ash)
    payload = await get_json(client, SOURCES["nasa-eonet"]["url"],
                             {"status": "open", "days": 10, "bbox": f"{w - m},{n + m},{e + m},{s - m}"}, timeout=90)
    return osrc.parse_eonet(payload, bbox, now), f"{len(payload.get('events', []))} open events in the wider area"


async def fetch_gdacs(client, bbox, now: datetime):
    payload = await get_json(client, SOURCES["gdacs"]["url"],
                             {"eventlist": "TC;FL;VO;WF", "alertlevel": "Green;Orange;Red"})
    return osrc.parse_gdacs(payload, bbox, now), f"{len(payload.get('features', []))} current events worldwide"


async def fetch_tsunami(client, bbox, now: datetime):
    feed = await get(client, SOURCES["tsunami-gov"]["url"], accept="application/atom+xml")
    entries = osrc.parse_tsunami_atom(feed.content)
    affects = {}
    for e in entries:
        if e["category"].lower() in osrc.TSUNAMI_LEVEL and e["cap"] and not e["no_threat"]:
            affects[e["id"]] = osrc.cap_mentions_region((await get(client, e["cap"], accept="*/*")).content)
    cats = ", ".join(sorted({e["category"] for e in entries})) or "none"
    return osrc.tsunami_items(entries, affects, bbox, now), f"latest bulletins: {cats}"


_region_zones: dict[tuple, tuple[float, list[str]]] = {}
_zone_shapes: dict[str, tuple[float, dict | None]] = {}


async def region_zones(client, bbox) -> list[str]:
    """NWS forecast, county and fire-weather zones under the region's centre and inset corners
    (cached for a day)."""
    cached = _region_zones.get(tuple(bbox))
    if cached and time.monotonic() - cached[0] < ZONE_CACHE_S:
        return cached[1]
    w, s, e, n = bbox
    pts = [((w + e) / 2, (s + n) / 2), (w + 0.2 * (e - w), s + 0.2 * (n - s)), (e - 0.2 * (e - w), s + 0.2 * (n - s)),
           (w + 0.2 * (e - w), n - 0.2 * (n - s)), (e - 0.2 * (e - w), n - 0.2 * (n - s))]
    zones = set()
    for lng, lat in pts:
        try:
            p = (await get_json(client, f"https://api.weather.gov/points/{lat:.4f},{lng:.4f}",
                                accept="application/geo+json"))["properties"]
        except Exception:  # noqa: BLE001 - another sample point usually works
            continue
        for k in ("forecastZone", "county", "fireWeatherZone"):
            if p.get(k):
                zones.add(p[k].rstrip("/").rsplit("/", 1)[-1])
    out = sorted(zones)
    if out:
        _region_zones[tuple(bbox)] = (time.monotonic(), out)
    return out


async def zone_shape(client, url: str) -> dict | None:
    cached = _zone_shapes.get(url)
    if cached and time.monotonic() - cached[0] < ZONE_CACHE_S:
        return cached[1]
    try:
        geom = (await get_json(client, url, accept="application/geo+json")).get("geometry")
    except Exception:  # noqa: BLE001 - the item keeps the region box
        geom = None
    if len(_zone_shapes) > 500:
        _zone_shapes.clear()
    _zone_shapes[url] = (time.monotonic(), geom)
    return geom


async def fetch_nws(client, bbox, now: datetime):
    zones = await region_zones(client, bbox)
    if not zones:
        raise RuntimeError("no NWS zones found for the region (outside the US?)")
    payload = await get_json(client, SOURCES["nws"]["url"], {"zone": ",".join(zones)}, accept="application/geo+json")
    items = osrc.parse_nws_alerts(payload, bbox, now)
    for it in items:
        polys = []
        for url in it.pop("affected_zones", []):
            g = await zone_shape(client, url)
            if g and g["type"] == "Polygon":
                polys.append(g["coordinates"])
            elif g and g["type"] == "MultiPolygon":
                polys.extend(g["coordinates"])
        if polys:
            it["geometry"] = {"type": "MultiPolygon", "coordinates": polys}
    return items, f"{len(payload.get('features', []))} active alerts for zones {', '.join(zones)}"


async def fetch_nwps(client, bbox, now: datetime):
    w, s, e, n = bbox
    m = 0.1
    base = SOURCES["nwps"]["url"]
    listing = await get_json(client, base, {"bbox.xmin": w - m, "bbox.ymin": s - m, "bbox.xmax": e + m,
                                            "bbox.ymax": n + m, "srid": "EPSG_4326"})
    items, checked = [], []
    for g in listing.get("gauges", []):
        if ((g.get("status") or {}).get("observed") or {}).get("floodCategory") in (None, "not_defined"):
            continue
        lid = g["lid"]
        detail = await get_json(client, f"{base}/{lid}")
        stageflow = await get_json(client, f"{base}/{lid}/stageflow")
        checked.append(lid)
        items.extend(osrc.parse_nwps(detail, stageflow, now))
    return items, f"gauges with flood stages checked: {', '.join(checked) or 'none'}"


async def _multi(client, url: str, boxes, params: dict) -> list[dict]:
    lats = ",".join(f"{(b[1] + b[3]) / 2:.4f}" for b in boxes)
    lngs = ",".join(f"{(b[0] + b[2]) / 2:.4f}" for b in boxes)
    data = await get_json(client, url, {"latitude": lats, "longitude": lngs, "timezone": "UTC", **params}, timeout=90)
    return data if isinstance(data, list) else [data]


async def fetch_open_meteo(client, bbox, now: datetime):
    boxes = sample_boxes(bbox)
    points = await _multi(client, SOURCES["open-meteo"]["url"], boxes, {
        "hourly": "precipitation,apparent_temperature,wind_speed_10m,wind_gusts_10m",
        "past_days": 18, "forecast_days": 4, "temperature_unit": "fahrenheit", "wind_speed_unit": "mph"})
    return osrc.parse_open_meteo(points, boxes, bbox, now), f"{len(points)} sample points"


async def fetch_air(client, bbox, now: datetime):
    boxes = sample_boxes(bbox)
    points = await _multi(client, SOURCES["open-meteo-air"]["url"], boxes,
                          {"hourly": "pm2_5", "past_days": 1, "forecast_days": 4})
    return osrc.parse_air_quality(points, boxes, now), f"{len(points)} sample points"


async def fetch_spc(client, bbox, now: datetime):
    items = []
    for day in (1, 2, 3):
        payload = await get_json(client, f"https://www.spc.noaa.gov/products/outlook/day{day}otlk_cat.nolyr.geojson")
        items.extend(osrc.parse_spc(payload, day, now))
    return items, "days 1-3"


async def fetch_ero(client, bbox, now: datetime):
    w, s, e, n = bbox
    items = []
    for day, layer in ((1, 0), (2, 1), (3, 2)):
        payload = await get_json(client, f"{SOURCES['noaa-wpc-ero']['url']}/{layer}/query", {
            "where": "1=1", "outFields": "*", "f": "geojson", "outSR": 4326, "inSR": 4326,
            "geometry": f"{w - NEAR_DEG},{s - NEAR_DEG},{e + NEAR_DEG},{n + NEAR_DEG}",
            "geometryType": "esriGeometryEnvelope", "spatialRel": "esriSpatialRelIntersects"})
        items.extend(osrc.parse_ero(payload, day, now))
    return items, "days 1-3"


async def fetch_quakes(client, bbox, now: datetime):
    cx, cy = osrc.bbox_center(bbox)
    payload = await get_json(client, SOURCES["usgs-quakes"]["url"], {
        "format": "geojson", "starttime": (now - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S"),
        "minmagnitude": 2.5, "latitude": f"{cy:.4f}", "longitude": f"{cx:.4f}",
        "maxradiuskm": osrc.AFTERSHOCK_RADIUS_KM})
    s = osrc.summarize_quakes(payload, now)
    note = (f"{s['count']} earthquakes M2.5+ within {osrc.AFTERSHOCK_RADIUS_KM} km in the past 7 days"
            + (f"; largest M{s['largestMag']:.1f} {s['largestPlace']}" if s["count"] else "")
            + ". Earthquakes cannot be predicted.")
    return osrc.parse_usgs_quakes(payload, bbox, now), note


FETCHERS = {
    "nasa-eonet": fetch_eonet, "gdacs": fetch_gdacs, "tsunami-gov": fetch_tsunami, "nws": fetch_nws,
    "nwps": fetch_nwps, "noaa-spc": fetch_spc, "noaa-wpc-ero": fetch_ero, "open-meteo": fetch_open_meteo,
    "open-meteo-air": fetch_air, "usgs-quakes": fetch_quakes,
}
assert set(FETCHERS) == set(SOURCES) == set(INTERVALS)
