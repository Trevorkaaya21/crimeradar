"""In-memory store of official alerts and Seattle Fire 911 calls, kept fresh by a background refresher.

The FastAPI lifespan (main.py) calls `start()`: it loads the last snapshot from
backend_data()/alerts_snapshot.json, so a restart (or a cold start on a free host) has something to
show right away, and then starts an asyncio task that fetches each feed on its own interval
(USGS 1 min, NWS 2 min, Seattle Fire 5 min, IPAWS 60 min). A failing feed backs off exponentially
(up to 30 min) without holding up the others. In offline mode (tests) the refresher never starts.

Alert lifecycle, per (source, source_id):
  * a fetch inserts or replaces the alert; an alert without a polygon of its own keeps the shape it had
    (NWS zone-based alerts get theirs from the cached zone shapes);
  * Update and Cancel messages end the alerts they reference ('superseded', 'cancelled');
  * an alert ends ('expired') at `expires`, or a day after it was sent when it has no `expires`;
  * NWS alerts that leave the feed have ended ('gone'); they reopen if they come back;
  * ended alerts are kept until a day after they were last seen in a feed, then dropped.

One-shot refresh of all feeds (writes the snapshot), from the repo root:

    PYTHONPATH=backend .venv/bin/python -m app.alerts_store --sources nws,usgs
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import shapely
from shapely.geometry import MultiPolygon, Point, Polygon, box, mapping, shape

from . import alerts_sources as src
from . import config
from .geo import haversine

log = logging.getLogger("crimeradar.alerts")

SOURCES = ("nws", "usgs", "ipaws", "seattle_fire", "spd_calls")
INTERVALS = {"usgs": 60, "nws": 120, "seattle_fire": 300, "ipaws": 3600, "spd_calls": 1800}  # seconds
MAX_BACKOFF = 1800
TICK = 5

ZONE_RETRY = timedelta(days=1)      # retry zones that had no shape after a day
ZONE_REFRESH = timedelta(days=30)   # zone shapes rarely change
MAX_ZONE_FETCHES = 300              # per run, to stay polite to api.weather.gov
NO_EXPIRES = timedelta(days=1)      # a message without `expires` counts for a day after it was sent
ENDED_KEEP = timedelta(days=1)      # ended alerts are dropped a day after they were last fetched
INCIDENT_RADIUS_M = 1000
INCIDENT_HOURS = 2
POLICE_KEEP = timedelta(days=7)     # SPD calls are published a few days late: keep a week of them

SNAPSHOT_NAME = "alerts_snapshot.json"
SNAPSHOT_VERSION = 1
ALERT_TIMES = ("sent", "effective", "onset", "expires", "ends", "fetched_at", "first_seen_at", "ended_at")
STATUS_TIMES = ("last_attempt_at", "last_success_at", "newest_item_at")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def snapshot_file() -> Path:
    return config.backend_data() / SNAPSHOT_NAME


# ---- geometry and lifecycle helpers ------------------------------

def to_multipolygon(geojson: dict | None) -> MultiPolygon | None:
    """GeoJSON (Polygon, MultiPolygon or a collection of them) -> one valid MultiPolygon, or None."""
    if not geojson:
        return None
    try:
        geom = shapely.make_valid(shape(geojson))
    except Exception as exc:
        log.warning("bad alert geometry (%s)", exc)
        return None
    polygons: list[Polygon] = []
    for part in getattr(geom, "geoms", [geom]):
        if isinstance(part, Polygon):
            polygons.append(part)
        elif isinstance(part, MultiPolygon):
            polygons.extend(part.geoms)
        elif hasattr(part, "geoms"):  # nested collection from make_valid
            polygons.extend(g for g in part.geoms if isinstance(g, Polygon))
    if not polygons:
        return None
    merged = shapely.unary_union(polygons)
    if merged.is_empty:
        return None
    return merged if isinstance(merged, MultiPolygon) else MultiPolygon([merged])


def alert_id(source: str, source_id: str) -> int:
    """Stable numeric id (fits in a JavaScript number), the same after a restart."""
    return int(hashlib.sha1(f"{source}:{source_id}".encode()).hexdigest()[:13], 16)


def end_time(alert: dict) -> datetime:
    if alert.get("expires"):
        return alert["expires"]
    if alert.get("sent"):
        return alert["sent"] + NO_EXPIRES
    return alert["fetched_at"] + NO_EXPIRES


def is_active(alert: dict, now: datetime) -> bool:
    return (alert["ended_at"] is None and alert.get("status") == "Actual"
            and alert.get("msg_type") != "Cancel" and end_time(alert) > now)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _newest(rows: list[dict], key: str) -> datetime | None:
    times = [r[key] for r in rows if r.get(key)]
    return max(times) if times else None


# ---- the store ---------------------------------------------------

class AlertStore:
    """Alerts, Seattle Fire calls, cached NWS zone shapes and per-feed status, guarded by one lock.

    Feed fetches are async; parsing and applying run in a worker thread, so request handlers
    (FastAPI's thread pool) read a consistent state under the same lock.
    """

    def __init__(self, snapshot: Path | None = None, area: str = "WA", ipaws_days: int = 7,
                 fire_hours: int = 6):
        self.snapshot = snapshot
        self.area, self.ipaws_days, self.fire_hours = area, ipaws_days, fire_hours
        self.lock = threading.RLock()
        self.alerts: dict[tuple[str, str], dict] = {}
        self.calls: dict[str, dict] = {}
        self.police: dict[str, dict] = {}
        self.zones: dict[str, dict] = {}
        self.status: dict[str, dict] = {}

    # ---- writes --------------------------------------------------

    def upsert_alerts(self, rows: list[dict], now: datetime | None = None) -> int:
        now = now or utcnow()
        with self.lock:
            for row in rows:
                key = (row["source"], row["source_id"])
                old = self.alerts.get(key)
                geom = to_multipolygon(row.get("geometry"))
                item = {k: v for k, v in row.items() if k not in ("geometry", "raw")}
                item["point"] = tuple(row["point"]) if row.get("point") else None
                item["id"] = old["id"] if old else alert_id(*key)
                item["geom"] = geom if geom is not None else (old["geom"] if old else None)
                item["geom_source"] = "alert" if geom is not None else (old["geom_source"] if old else None)
                item["first_seen_at"] = old["first_seen_at"] if old else now
                item["fetched_at"] = now
                reopen = old is None or old["end_reason"] == "gone"
                item["ended_at"] = None if reopen else old["ended_at"]
                item["end_reason"] = None if reopen else old["end_reason"]
                self.alerts[key] = item
            # Updates and cancels end the messages they reference.
            for row in rows:
                if row["refs"] and row["msg_type"] in ("Update", "Cancel"):
                    reason = "cancelled" if row["msg_type"] == "Cancel" else "superseded"
                    for ref in row["refs"]:
                        target = self.alerts.get((row["source"], ref))
                        if target and target["ended_at"] is None:
                            target["ended_at"], target["end_reason"] = now, reason
                if row["msg_type"] == "Cancel":
                    own = self.alerts[(row["source"], row["source_id"])]
                    own["ended_at"] = own["ended_at"] or now
                    own["end_reason"] = own["end_reason"] or "cancelled"
        return len(rows)

    def mark_expired(self, now: datetime | None = None) -> int:
        now = now or utcnow()
        n = 0
        with self.lock:
            for a in self.alerts.values():
                if a["ended_at"] is None and end_time(a) <= now:
                    a["ended_at"], a["end_reason"] = end_time(a), "expired"
                    n += 1
        return n

    def mark_gone(self, source: str, feed: str, seen_ids: list[str], now: datetime | None = None) -> int:
        """Open alerts from the same feed that are no longer in it have ended."""
        now = now or utcnow()
        seen = set(seen_ids)
        n = 0
        with self.lock:
            for a in self.alerts.values():
                if (a["source"] == source and a["feed"] == feed and a["ended_at"] is None
                        and a["source_id"] not in seen):
                    a["ended_at"], a["end_reason"] = now, "gone"
                    n += 1
        return n

    def zones_to_fetch(self, now: datetime | None = None) -> list[str]:
        """NWS zone URLs that open, shapeless alerts need and the cache lacks (or holds stale)."""
        now = now or utcnow()
        wanted: list[str] = []
        with self.lock:
            for a in self.alerts.values():
                if a["source"] != "nws" or a["geom"] is not None or a["ended_at"] is not None:
                    continue
                for url in a.get("zones") or []:
                    cached = self.zones.get(url)
                    stale = (cached is None
                             or (cached["geom"] is None and cached["fetched_at"] < now - ZONE_RETRY)
                             or cached["fetched_at"] < now - ZONE_REFRESH)
                    if stale and url not in wanted:
                        wanted.append(url)
        return wanted[:MAX_ZONE_FETCHES]

    def set_zone(self, zone: dict, now: datetime | None = None) -> None:
        with self.lock:
            self.zones[zone["zone_url"]] = {"zone_id": zone["zone_id"], "name": zone.get("name"),
                                            "geom": to_multipolygon(zone.get("geometry")),
                                            "fetched_at": now or utcnow()}

    def fill_zone_geometries(self) -> int:
        """Give open NWS alerts without a polygon the union of their cached zone shapes."""
        filled = 0
        with self.lock:
            for a in self.alerts.values():
                if a["source"] != "nws" or a["geom"] is not None or a["ended_at"] is not None:
                    continue
                shapes = [self.zones[u]["geom"] for u in a.get("zones") or []
                          if u in self.zones and self.zones[u]["geom"] is not None]
                if not shapes:
                    continue
                geom = to_multipolygon(mapping(shapely.unary_union(shapes)))
                if geom is not None:
                    a["geom"], a["geom_source"] = geom, "zones"
                    filled += 1
        return filled

    def upsert_calls(self, calls: list[dict]) -> int:
        with self.lock:
            for c in calls:
                self.calls[c["source_call_id"]] = dict(c)
        return len(calls)

    def upsert_police(self, calls: list[dict]) -> int:
        with self.lock:
            for c in calls:
                self.police[c["source_call_id"]] = dict(c)
        return len(calls)

    def prune(self, now: datetime | None = None) -> None:
        now = now or utcnow()
        with self.lock:
            for key in [k for k, a in self.alerts.items()
                        if a["ended_at"] is not None and a["fetched_at"] < now - ENDED_KEEP]:
                del self.alerts[key]
            oldest_call = now - timedelta(hours=self.fire_hours)
            for key in [k for k, c in self.calls.items() if c["call_time"] < oldest_call]:
                del self.calls[key]
            for key in [k for k, c in self.police.items() if c["call_time"] < now - POLICE_KEEP]:
                del self.police[key]

    def record_status(self, feed: str, ok: bool, count: int | None = None, newest: datetime | None = None,
                      error: str | None = None, now: datetime | None = None) -> None:
        now = now or utcnow()
        with self.lock:
            s = self.status.setdefault(feed, {"last_attempt_at": None, "last_success_at": None,
                                              "last_error": None, "last_count": None, "newest_item_at": None})
            s["last_attempt_at"] = now
            if ok:
                s.update(last_success_at=now, last_error=None, last_count=count, newest_item_at=newest)
            else:
                s["last_error"] = (error or "")[:500]

    # ---- reads ---------------------------------------------------

    def active_for_point(self, lat: float, lng: float, now: datetime | None = None) -> list[tuple[dict, float]]:
        """Active alerts whose polygon covers the point, or whose epicenter radius reaches it -> (alert, km)."""
        now = now or utcnow()
        pt = Point(lng, lat)
        out = []
        with self.lock:
            for a in self.alerts.values():
                if not is_active(a, now):
                    continue
                if a["geom"] is not None:
                    if a["geom"].covers(pt):
                        out.append((dict(a), 0.0))
                elif a["point"] is not None and a.get("radius_km") is not None:
                    km = haversine((lat, lng), (a["point"][1], a["point"][0])) / 1000
                    if km <= a["radius_km"]:
                        out.append((dict(a), km))
        return out

    def incidents_near(self, lat: float, lng: float, now: datetime | None = None) -> list[tuple[dict, float]]:
        """Seattle Fire calls in the last INCIDENT_HOURS within INCIDENT_RADIUS_M, newest first -> (call, km)."""
        since = (now or utcnow()) - timedelta(hours=INCIDENT_HOURS)
        out = []
        with self.lock:
            for c in self.calls.values():
                if c["call_time"] <= since or c["lat"] is None or c["lng"] is None:
                    continue
                meters = haversine((lat, lng), (c["lat"], c["lng"]))
                if meters <= INCIDENT_RADIUS_M:
                    out.append((dict(c), meters / 1000))
        out.sort(key=lambda x: x[0]["call_time"], reverse=True)
        return out[:200]

    def active_in_bbox(self, west: float, south: float, east: float, north: float,
                       now: datetime | None = None) -> list[dict]:
        now = now or utcnow()
        env = box(west, south, east, north)
        out = []
        with self.lock:
            for a in self.alerts.values():
                if not is_active(a, now):
                    continue
                if a["geom"] is not None:
                    if a["geom"].intersects(env):
                        out.append(dict(a))
                elif a["point"] is not None and a.get("radius_km") is not None:
                    lng, lat = a["point"]
                    nearest = (min(max(lat, south), north), min(max(lng, west), east))
                    if haversine((lat, lng), nearest) <= a["radius_km"] * 1000:
                        out.append(dict(a))
        return sorted(out, key=lambda a: a["id"])

    def counts(self, now: datetime | None = None) -> dict[str, tuple[int, int]]:
        """source -> (active, stored); seattle_fire counts calls in the incident window."""
        now = now or utcnow()
        counts: dict[str, list[int]] = {}
        with self.lock:
            for a in self.alerts.values():
                c = counts.setdefault(a["source"], [0, 0])
                c[0] += is_active(a, now)
                c[1] += 1
            since = now - timedelta(hours=INCIDENT_HOURS)
            counts["seattle_fire"] = [sum(1 for c in self.calls.values() if c["call_time"] > since),
                                      len(self.calls)]
            counts["spd_calls"] = [len(self.police), len(self.police)]
        return {k: (v[0], v[1]) for k, v in counts.items()}

    def recent_calls(self, hours: float, now: datetime | None = None) -> list[dict]:
        """Seattle Fire calls of the last `hours` with a location, newest first (copies)."""
        since = (now or utcnow()) - timedelta(hours=hours)
        with self.lock:
            calls = [dict(c) for c in self.calls.values() if c["call_time"] > since and c.get("lat") is not None]
        return sorted(calls, key=lambda c: c["call_time"], reverse=True)

    def police_calls(self, limit: int = 200) -> list[dict]:
        """The newest published SPD street-crime 911 calls, newest first (copies)."""
        with self.lock:
            calls = [dict(c) for c in self.police.values()]
        return sorted(calls, key=lambda c: c["call_time"], reverse=True)[:limit]

    def feed_status(self) -> dict[str, dict]:
        with self.lock:
            return {k: dict(v) for k, v in self.status.items()}

    def updated_at(self) -> datetime | None:
        with self.lock:
            times = [s["last_success_at"] for s in self.status.values() if s.get("last_success_at")]
        return max(times) if times else None

    # ---- snapshot ------------------------------------------------

    def to_json(self) -> dict:
        with self.lock:
            alerts = []
            for a in self.alerts.values():
                item = {k: (_iso(a[k]) if k in ALERT_TIMES else a[k]) for k in a if k != "geom"}
                item["geom"] = mapping(a["geom"]) if a["geom"] is not None else None
                alerts.append(item)
            calls = [{**c, "call_time": _iso(c["call_time"])} for c in self.calls.values()]
            police = [{**c, "call_time": _iso(c["call_time"])} for c in self.police.values()]
            status = {f: {k: (_iso(v) if k in STATUS_TIMES else v) for k, v in s.items()}
                      for f, s in self.status.items()}
        return {"version": SNAPSHOT_VERSION, "savedAt": _iso(utcnow()),
                "alerts": alerts, "calls": calls, "police": police, "status": status}

    def save_snapshot(self, path: Path | None = None) -> None:
        path = path or self.snapshot
        if path is None:
            return
        data = json.dumps(self.to_json(), separators=(",", ":"))
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(data)
        os.replace(tmp, path)

    def load_snapshot(self, path: Path | None = None) -> bool:
        path = path or self.snapshot
        if path is None or not path.exists():
            return False
        try:
            data = json.loads(path.read_text())
            if data.get("version") != SNAPSHOT_VERSION:
                raise ValueError(f"unknown snapshot version {data.get('version')}")
            alerts = {}
            for item in data["alerts"]:
                a = {k: (_parse(v) if k in ALERT_TIMES else v) for k, v in item.items()}
                a["geom"] = to_multipolygon(item["geom"])
                a["point"] = tuple(a["point"]) if a.get("point") else None
                alerts[(a["source"], a["source_id"])] = a
            calls = {c["source_call_id"]: {**c, "call_time": _parse(c["call_time"])} for c in data["calls"]}
            police = {c["source_call_id"]: {**c, "call_time": _parse(c["call_time"])} for c in data.get("police", [])}
            status = {f: {k: (_parse(v) if k in STATUS_TIMES else v) for k, v in s.items()}
                      for f, s in data["status"].items()}
        except Exception as exc:
            log.warning("ignoring alerts snapshot %s (%s: %s)", path, type(exc).__name__, exc)
            return False
        with self.lock:
            self.alerts, self.calls, self.police, self.status = alerts, calls, police, status
        log.info("alerts snapshot loaded: %d alerts, %d calls", len(alerts), len(calls))
        return True

    # ---- refresh one feed ----------------------------------------

    def _apply(self, name: str, payload: Any) -> tuple[dict, list[dict], datetime | None]:
        """Parse and store one feed payload (runs in a worker thread: the classifier may load here)."""
        now = utcnow()
        summary: dict = {"source": name}
        if name == "nws":
            feed = src.nws_feed_key(self.area)
            rows = src.parse_nws(payload, feed)
            summary["alerts"] = self.upsert_alerts(rows, now)
            summary["gone"] = self.mark_gone("nws", feed, [r["source_id"] for r in rows], now)
            newest = _newest(rows, "sent")
        elif name == "usgs":
            rows = src.parse_usgs(payload, now)
            summary["alerts"] = self.upsert_alerts(rows, now)
            newest = _newest(rows, "sent")
        elif name == "ipaws":
            rows = src.parse_ipaws(payload)
            summary["records"] = len(payload)
            summary["alerts"] = self.upsert_alerts(rows, now)
            newest = max([src.parse_time(r.get("sent")) for r in payload if r.get("sent")], default=None)
        elif name == "seattle_fire":
            rows = src.parse_seattle_fire(payload)
            summary["calls"] = self.upsert_calls(rows)
            summary["shown"] = sum(1 for c in rows if not c["hidden"])
            newest = _newest(rows, "call_time")
        elif name == "spd_calls":
            rows = src.parse_spd_calls(payload)
            summary["calls"] = self.upsert_police(rows)
            newest = _newest(rows, "call_time")
        else:
            raise ValueError(f"unknown source {name}")
        return summary, rows, newest

    async def refresh_feed(self, client, name: str) -> dict:
        """Fetch, parse and store one feed, then save the snapshot. -> summary. Raises on failure."""
        if name == "nws":
            payload = await src.fetch_nws(client, self.area)
        elif name == "usgs":
            payload = await src.fetch_usgs(client)
        elif name == "ipaws":
            payload = await src.fetch_ipaws(client, days=self.ipaws_days)
        elif name == "seattle_fire":
            payload = await src.fetch_seattle_fire(client, hours=self.fire_hours)
        elif name == "spd_calls":
            payload = await src.fetch_spd_calls(client)
        else:
            raise ValueError(f"unknown source {name}")
        summary, rows, newest = await asyncio.to_thread(self._apply, name, payload)
        if name == "nws":
            summary["zones_fetched"] = await self._fetch_zones(client)
            summary["zone_filled"] = self.fill_zone_geometries()
        summary["expired"] = self.mark_expired()
        self.record_status(name, True, count=len(rows), newest=newest)
        self.prune()
        await asyncio.to_thread(self.save_snapshot)
        return summary

    async def _fetch_zones(self, client) -> int:
        fetched = 0
        for url in self.zones_to_fetch():
            try:
                zone = src.parse_zone(url, await src.fetch_zone(client, url))
            except Exception as exc:
                log.warning("zone %s: %s", url, exc)
                continue
            self.set_zone(zone)
            fetched += 1
        return fetched

    async def refresh_safely(self, client, name: str) -> bool:
        """refresh_feed, logging and recording a failure instead of raising."""
        started = time.monotonic()
        try:
            summary = await self.refresh_feed(client, name)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            log.warning("%s failed (%s); retry with backoff", name, error)
            self.record_status(name, False, error=error)
            return False
        summary["seconds"] = round(time.monotonic() - started, 1)
        log.info("%s", summary)
        return True


STORE = AlertStore()


# ---- background refresher ------------------------------------------

class Feed:
    def __init__(self, name: str, interval: int):
        self.name, self.interval = name, interval
        self.next_run = 0.0
        self.failures = 0

    def done(self, ok: bool) -> None:
        self.failures = 0 if ok else self.failures + 1
        delay = self.interval if ok else min(MAX_BACKOFF, self.interval * 2 ** self.failures)
        self.next_run = time.monotonic() + delay


async def run_refresher(store: AlertStore, client=None, intervals: dict[str, int] = INTERVALS,
                        tick: float = TICK) -> None:
    """Fetch each feed on its own interval until cancelled."""
    feeds = [Feed(name, seconds) for name, seconds in intervals.items()]
    log.info("alerts refresher: %s", ", ".join(f"{f.name} every {f.interval}s" for f in feeds))
    async with (client or src.http_client()) as c:
        while True:
            now = time.monotonic()
            for feed in feeds:
                if feed.next_run <= now:
                    feed.done(await store.refresh_safely(c, feed.name))
            await asyncio.sleep(tick)


def start() -> asyncio.Task | None:
    """Load the snapshot and, unless offline, start the refresher. Call from the app lifespan."""
    STORE.snapshot = snapshot_file()
    STORE.load_snapshot()
    if config.offline():
        log.info("offline: alert feeds are not refreshed")
        return None
    return asyncio.create_task(run_refresher(STORE), name="alerts-refresher")


async def stop(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


# ---- one-shot refresh ----------------------------------------------

async def refresh_once(store: AlertStore, sources: list[str]) -> list[dict]:
    results = []
    async with src.http_client() as client:
        for name in sources:
            ok = await store.refresh_safely(client, name)
            results.append({"source": name, "ok": ok, **store.feed_status().get(name, {})})
    return results


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(description="Fetch the alert feeds once and write the snapshot.")
    ap.add_argument("--sources", default=",".join(SOURCES), help=f"comma list of {', '.join(SOURCES)}")
    ap.add_argument("--area", default="WA", help="NWS state/marine area code (default WA)")
    ap.add_argument("--ipaws-days", type=int, default=7, help="IPAWS archive window in days (default 7)")
    ap.add_argument("--fire-hours", type=int, default=6, help="Seattle Fire window in hours (default 6)")
    args = ap.parse_args()
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    bad = set(sources) - set(SOURCES)
    if bad:
        raise SystemExit(f"unknown sources: {', '.join(sorted(bad))}")
    store = AlertStore(snapshot=snapshot_file(), area=args.area, ipaws_days=args.ipaws_days,
                       fire_hours=args.fire_hours)
    store.load_snapshot()
    results = asyncio.run(refresh_once(store, sources))
    for r in results:
        print(json.dumps(r, default=str))
    if not any(r["ok"] for r in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
