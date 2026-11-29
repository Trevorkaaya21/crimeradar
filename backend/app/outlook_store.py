"""In-memory hazard outlook (what may be coming in the next ~72 hours), kept fresh by a background
refresher, the same way alerts_store.py keeps the official alerts.

The FastAPI lifespan (main.py) calls `start()`: it loads the last snapshot from
backend_data()/outlook_snapshot.json, so a restart (or a cold start on a free host) has an outlook
right away, and then starts an asyncio task that fetches each source on its own interval
(outlook_feeds.INTERVALS: tsunami.gov every 5 minutes up to the model forecasts every hour). A
failing source backs off exponentially (up to an hour) and keeps its previous items until they
expire; its error shows in /api/outlook/sources. In offline mode (tests) the refresher never starts.

Each successful fetch replaces that source's items. An item's area is its polygon, or, when the item
names hazard-zone kinds (a tsunami warning, a river forecast, a landslide threshold), the mapped
zones of those kinds inside that polygon (app.geodata footprints). Items whose area does not come
within ~25 km (0.25 degrees) of the region are dropped; of nested outlook polygons (SPC, WPC) only
the most serious one is kept. Items are dropped an hour after they end.

One-shot refresh of every source (writes the snapshot), from the repo root:

    PYTHONPATH=backend .venv/bin/python -m app.outlook_store
    PYTHONPATH=backend .venv/bin/python -m app.outlook_store --sources nws,open-meteo
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import Point, box, mapping

from . import config, geodata
from . import outlook_feeds as feeds
from . import outlook_sources as osrc
from .alerts_store import to_multipolygon
from .geo import SEATTLE, LocalProjection

log = logging.getLogger("crimeradar.outlook")

REGION = (SEATTLE["west"], SEATTLE["south"], SEATTLE["east"], SEATTLE["north"])
NEAR_DEG = 0.25            # items are kept when their area comes within ~25 km of the region
NEAR_M = 25_000            # a point's outlook: items whose area is within 25 km of it
ENDED_KEEP = timedelta(hours=1)
MAX_BACKOFF = 3600
TICK = 5
SNAPSHOT_NAME = "outlook_snapshot.json"
SNAPSHOT_VERSION = 1
ITEM_TIMES = ("valid_from", "valid_to")
STATUS_TIMES = ("last_fetch", "last_success")
DECIMALS = 5


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def snapshot_file() -> Path:
    return config.backend_data() / SNAPSHOT_NAME


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


# ---- areas ----------------------------------------------------------------------------------

def item_area(geometry: dict | None, zones: list[str] | None = None):
    """The item's polygon as a MultiPolygon, narrowed to the mapped zones of `zones` inside it when
    any are built (otherwise the polygon itself). None when the geometry is unusable."""
    geom = to_multipolygon(geometry)
    if geom is None or not zones:
        return geom
    parts = [fp for fp in (geodata.zone_footprint(k) for k in zones) if fp is not None and not fp.is_empty]
    if not parts:
        return geom
    clipped = to_multipolygon(mapping(shapely.intersection(shapely.union_all(parts), geom)))
    return clipped if clipped is not None else geom


def distance_m(area, lat: float, lng: float) -> float:
    """Metres from the point to the area (0 inside), measured in a projection centred on the point."""
    if area.covers(Point(lng, lat)):
        return 0.0
    proj = LocalProjection(lat, lng)

    def to_xy(c: np.ndarray) -> np.ndarray:
        return np.column_stack(((c[:, 0] - lng) * proj.kx, (c[:, 1] - lat) * proj.ky))

    return float(shapely.transform(area, to_xy).distance(Point(0, 0)))


def round_coords(geom):
    return shapely.transform(geom, lambda c: np.round(c, DECIMALS))


# ---- the store ------------------------------------------------------------------------------

class OutlookStore:
    """Outlook items per source and per-source status, guarded by one lock.

    Fetches are async; area clipping runs in a worker thread, so request handlers (FastAPI's thread
    pool) read a consistent state under the same lock.
    """

    def __init__(self, snapshot: Path | None = None, region=REGION):
        self.snapshot = snapshot
        self.region = tuple(region)
        self.lock = threading.RLock()
        self.items: dict[str, list[dict]] = {}
        self.status: dict[str, dict] = {}

    # ---- writes ----------------------------------------------------

    def prepare(self, items: list[dict]) -> list[dict]:
        """Give each parsed item its area, drop the ones far from the region, keep the most serious
        of nested polygons."""
        w, s, e, n = self.region
        near = box(w - NEAR_DEG, s - NEAR_DEG, e + NEAR_DEG, n + NEAR_DEG)
        kept = []
        for it in items:
            area = item_area(it.get("geometry"), it.get("zones"))
            if area is None or not area.intersects(near):
                continue
            kept.append({k: v for k, v in it.items() if k not in ("geometry", "affected_zones")} | {"area": area})
        return osrc.most_serious_per_group(kept)

    def replace(self, source: str, items: list[dict]) -> int:
        with self.lock:
            self.items[source] = items
        return len(items)

    def prune(self, now: datetime | None = None) -> int:
        now = now or utcnow()
        dropped = 0
        with self.lock:
            for source, items in self.items.items():
                keep = [it for it in items if it["valid_to"] >= now - ENDED_KEEP]
                dropped += len(items) - len(keep)
                self.items[source] = keep
        return dropped

    def record_status(self, source: str, ok: bool, message: str | None = None, count: int | None = None,
                      now: datetime | None = None) -> None:
        now = now or utcnow()
        with self.lock:
            s = self.status.setdefault(source, {"last_fetch": None, "last_success": None, "status": "never",
                                                "message": None, "item_count": None})
            s["last_fetch"] = now
            s["status"] = "ok" if ok else "error"
            s["message"] = (message or "")[:500] or None
            if ok:
                s["last_success"] = now
                s["item_count"] = count

    # ---- reads -----------------------------------------------------

    def active(self, now: datetime | None = None) -> list[dict]:
        now = now or utcnow()
        with self.lock:
            return [dict(it) for items in self.items.values() for it in items if it["valid_to"] > now]

    def near_point(self, lat: float, lng: float, radius_m: float = NEAR_M,
                   now: datetime | None = None) -> list[tuple[dict, float]]:
        """Active items whose area is within radius_m of the point -> (item, metres), most serious
        first (level, confidence), then nearest, earliest and by id."""
        dlat = radius_m / 111_320
        dlng = radius_m / (111_320 * max(np.cos(np.radians(lat)), 0.01))
        out = []
        for it in self.active(now):
            w, s, e, n = it["area"].bounds
            if lng < w - dlng or lng > e + dlng or lat < s - dlat or lat > n + dlat:
                continue
            d = distance_m(it["area"], lat, lng)
            if d <= radius_m:
                out.append((it, d))
        out.sort(key=lambda x: (-osrc.LEVEL_RANK[x[0]["level"]], -osrc.CONFIDENCE_RANK[x[0]["confidence"]], x[1],
                                x[0]["valid_from"], x[0]["id"]))
        return out

    def in_bbox(self, bbox, now: datetime | None = None) -> list[dict]:
        """Active items whose area overlaps the box, least serious first (drawn first), then by id."""
        env = box(*bbox)
        out = [it for it in self.active(now) if it["area"].intersects(env)]
        return sorted(out, key=lambda it: (osrc.LEVEL_RANK[it["level"]], it["id"]))

    def source_status(self) -> dict[str, dict]:
        with self.lock:
            return {k: dict(v) for k, v in self.status.items()}

    def counts(self, now: datetime | None = None) -> dict[str, int]:
        now = now or utcnow()
        with self.lock:
            return {k: sum(1 for it in v if it["valid_to"] > now) for k, v in self.items.items()}

    def updated_at(self) -> datetime | None:
        with self.lock:
            times = [s["last_success"] for s in self.status.values() if s.get("last_success")]
        return max(times) if times else None

    # ---- snapshot --------------------------------------------------

    def to_json(self) -> dict:
        with self.lock:
            items = {source: [{**{k: (_iso(v) if k in ITEM_TIMES else v) for k, v in it.items() if k != "area"},
                               "area": mapping(round_coords(it["area"]))} for it in its]
                     for source, its in self.items.items()}
            status = {k: {f: (_iso(v) if f in STATUS_TIMES else v) for f, v in s.items()}
                      for k, s in self.status.items()}
        return {"version": SNAPSHOT_VERSION, "savedAt": _iso(utcnow()), "region": list(self.region),
                "items": items, "status": status}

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
            items = {}
            for source, its in data["items"].items():
                items[source] = []
                for raw in its:
                    it = {k: (_parse(v) if k in ITEM_TIMES else v) for k, v in raw.items() if k != "area"}
                    it["area"] = to_multipolygon(raw["area"])
                    if it["area"] is not None:
                        items[source].append(it)
            status = {k: {f: (_parse(v) if f in STATUS_TIMES else v) for f, v in s.items()}
                      for k, s in data["status"].items()}
        except Exception as exc:  # noqa: BLE001 - a bad snapshot must not stop the app
            log.warning("ignoring outlook snapshot %s (%s: %s)", path, type(exc).__name__, exc)
            return False
        with self.lock:
            self.items, self.status = items, status
        log.info("outlook snapshot loaded: %d items", sum(len(v) for v in items.values()))
        return True

    # ---- refresh one source ----------------------------------------

    def _apply(self, source: str, items: list[dict]) -> int:
        return self.replace(source, self.prepare(items))

    async def refresh_source(self, client, source: str) -> dict:
        """Fetch, parse and store one source, then save the snapshot. -> summary. Raises on failure."""
        now = utcnow()
        items, note = await feeds.FETCHERS[source](client, self.region, now)
        kept = await asyncio.to_thread(self._apply, source, items)
        self.record_status(source, True, note, kept)
        self.prune()
        await asyncio.to_thread(self.save_snapshot)
        return {"source": source, "parsed": len(items), "kept": kept, "note": note}

    async def refresh_safely(self, client, source: str) -> bool:
        started = time.monotonic()
        try:
            summary = await self.refresh_source(client, source)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one broken source must not stop the rest
            error = f"{type(exc).__name__}: {exc}"
            log.warning("outlook %s failed (%s); retry with backoff", source, error)
            self.record_status(source, False, error)
            return False
        summary["seconds"] = round(time.monotonic() - started, 1)
        log.info("outlook %s", summary)
        return True


STORE = OutlookStore()


# ---- background refresher -------------------------------------------------------------------

class Feed:
    def __init__(self, name: str, interval: int):
        self.name, self.interval = name, interval
        self.next_run = 0.0
        self.failures = 0

    def done(self, ok: bool) -> None:
        self.failures = 0 if ok else self.failures + 1
        delay = self.interval if ok else min(MAX_BACKOFF, self.interval * 2 ** self.failures)
        self.next_run = time.monotonic() + delay


async def run_refresher(store: OutlookStore, client=None, intervals: dict[str, int] = feeds.INTERVALS,
                        tick: float = TICK) -> None:
    """Fetch each source on its own interval until cancelled."""
    from .alerts_sources import http_client

    sources = [Feed(name, seconds) for name, seconds in intervals.items()]
    log.info("outlook refresher: %s", ", ".join(f"{f.name} every {f.interval}s" for f in sources))
    async with (client or http_client()) as c:
        while True:
            now = time.monotonic()
            for feed in sources:
                if feed.next_run <= now:
                    feed.done(await store.refresh_safely(c, feed.name))
            await asyncio.sleep(tick)


def start() -> asyncio.Task | None:
    """Load the snapshot and, unless offline, start the refresher. Call from the app lifespan."""
    STORE.snapshot = snapshot_file()
    STORE.load_snapshot()
    if config.offline():
        log.info("offline: outlook sources are not refreshed")
        return None
    return asyncio.create_task(run_refresher(STORE), name="outlook-refresher")


async def stop(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


# ---- one-shot refresh -----------------------------------------------------------------------

async def refresh_once(store: OutlookStore, sources: list[str]) -> list[dict]:
    from .alerts_sources import http_client

    results = []
    async with http_client() as client:
        for name in sources:
            ok = await store.refresh_safely(client, name)
            results.append({"source": name, "ok": ok, "active": store.counts().get(name, 0),
                            **store.source_status().get(name, {})})
    return results


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(description="Fetch the outlook sources once and write the snapshot.")
    ap.add_argument("--sources", default=",".join(feeds.FETCHERS), help=f"comma list of {', '.join(feeds.FETCHERS)}")
    ap.add_argument("--bbox", help="west,south,east,north (default: the Seattle box)")
    args = ap.parse_args()
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    bad = set(sources) - set(feeds.FETCHERS)
    if bad:
        raise SystemExit(f"unknown sources: {', '.join(sorted(bad))}")
    region = tuple(float(v) for v in args.bbox.split(",")) if args.bbox else REGION
    store = OutlookStore(snapshot=snapshot_file(), region=region)
    store.load_snapshot()
    results = asyncio.run(refresh_once(store, sources))
    for r in results:
        print(json.dumps(r, default=str))
    if not any(r["ok"] for r in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
