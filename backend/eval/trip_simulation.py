"""Simulation of 1,000 trips: does CrimeRadar's route scoring actually help?

    python backend/eval/trip_simulation.py --trips 1000 --seed 42 --workers 8

Three questions, one run:

1. **What the app does.** Sample synthetic trips between Seattle blocks where people actually are, run
   the real pipeline (`plan_trip`, preference=balanced, lens=walk) with the live risk model, and record
   fastest vs recommended minutes and crime exposure.
2. **Backtest (the honest proof).** Rebuild the risk model from data *before* a cutoff (the analysis
   window start), plan the same trips with it, then count the walk-lens crimes that actually happened
   in the next 12 months within 60 m of each route, on the same kind of day and within an hour of when
   the traveller passes. Does the recommended route pass fewer real crimes than the fastest one?
3. **Fairness.** Which neighborhoods do recommended routes steer around, do detours pile onto a few
   neighborhoods, and do trips that start in high-crime neighborhoods pay more extra minutes?

Routing: point OSRM_URL / VALHALLA_URL at the local servers in backend/routing (see backend/README.md).
With the public FOSSGIS servers the run is throttled to one request per second on one worker.

Outputs (backend/eval/output/): trips.csv, sample.csv, summary.json, RESULTS.md and slide charts.
Trips are synthetic: start and end points are block-level locations of public police reports.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock

import numpy as np
import pandas as pd

if __package__ in (None, ""):  # run as a script: make `import app` work
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb  # noqa: E402
from scipy.spatial import cKDTree  # noqa: E402

from app import config  # noqa: E402
from app.geo import SEATTLE_XY, Pt, densify, haversine  # noqa: E402
from app.scoring.riskmodel import EVIDENCE_RADIUS_M, GRID, N_CELLS, RiskModel  # noqa: E402
from app.scoring.routing import Router, RoutingError  # noqa: E402
from app.scoring.service import TripError, plan_trip  # noqa: E402

OUTPUT = Path(__file__).resolve().parent / "output"
LENS = "walk"
PREFERENCE = "balanced"
WALK_SHARE = 0.8
BOUNDS_M = {"walk": (500.0, 3000.0), "bike": (1000.0, 5000.0)}
MIN_CELL_REPORTS = 5          # a block "where people are": at least this many reports of any kind
SNAP_M = 150.0                # a destination must be a real block within this distance of the target
MATCH_RADIUS_M = EVIDENCE_RADIUS_M
BOOTSTRAP = 5000

# Share of trips leaving in each hour (rough shape of US household travel surveys: commute peaks on
# weekdays, a late-morning-to-evening plateau on weekends, few trips at night but never zero).
HOUR_WEIGHTS = {
    "weekday": [1.0, 0.7, 0.6, 0.6, 0.7, 1.1, 2.2, 4.6, 6.0, 4.6, 4.3, 4.9,
                6.0, 5.6, 5.4, 6.2, 7.4, 7.9, 6.4, 5.0, 3.9, 3.0, 2.2, 1.3],
    "weekend": [1.6, 1.2, 1.0, 0.7, 0.6, 0.6, 0.8, 1.6, 3.0, 4.6, 5.9, 6.6,
                7.0, 7.0, 6.8, 6.6, 6.5, 6.3, 5.8, 5.0, 4.2, 3.4, 2.6, 1.9],
}


# ---------------------------------------------------------------- places and neighborhoods

def load_places(exports: Path, min_reports: int = MIN_CELL_REPORTS) -> pd.DataFrame:
    """Unique block-level report locations (any lens, any date) in grid cells with at least
    `min_reports` reports: the sampling frame for trip ends. Sorted, so sampling is reproducible."""
    con = duckdb.connect()
    df = con.execute(f"""
        select latitude as lat, longitude as lng, count(*) as reports
        from read_parquet('{exports / "incidents.parquet"}')
        where has_location and latitude is not null
        group by 1, 2
    """).df()
    con.close()
    df["cell"] = [GRID.cell(a, b) for a, b in zip(df.lat, df.lng)]
    df = df[df.cell >= 0]
    per_cell = df.groupby("cell").reports.sum()
    df = df[df.cell.map(per_cell) >= min_reports]
    return df.sort_values(["lat", "lng"]).reset_index(drop=True)


def cell_neighborhoods(exports: Path) -> np.ndarray:
    """Neighborhood of every grid cell: the most common police neighborhood of its reports, or of the
    nearest cell with reports."""
    con = duckdb.connect()
    df = con.execute(f"""
        select latitude as lat, longitude as lng, neighborhood
        from read_parquet('{exports / "incidents.parquet"}')
        where has_location and latitude is not null and neighborhood is not null
          and neighborhood not in ('UNKNOWN', '-', '')
    """).df()
    con.close()
    df["cell"] = [GRID.cell(a, b) for a, b in zip(df.lat, df.lng)]
    df = df[df.cell >= 0]
    mode = (df.groupby(["cell", "neighborhood"]).size().reset_index(name="n")
            .sort_values(["cell", "n", "neighborhood"], ascending=[True, False, True])
            .drop_duplicates("cell"))
    out = np.full(N_CELLS, "UNKNOWN", dtype=object)
    if mode.empty:
        return out
    labelled = mode.cell.to_numpy()
    out[labelled] = mode.neighborhood.to_numpy()
    centers = np.array([SEATTLE_XY.to_xy(*GRID.center(int(c))) for c in labelled])
    tree = cKDTree(centers)
    every = [r * 100 + c for r in range(GRID.rows) for c in range(GRID.cols)]
    missing = [c for c in every if out[c] == "UNKNOWN"]
    if missing:
        _, idx = tree.query([SEATTLE_XY.to_xy(*GRID.center(c)) for c in missing])
        out[missing] = mode.neighborhood.to_numpy()[idx]
    return out


def neighborhood_walk_reports(exports: Path, start: datetime, end: datetime) -> pd.Series:
    """Located walk-lens reports per neighborhood in [start, end): how "high-crime" a neighborhood is."""
    con = duckdb.connect()
    s = con.execute(f"""
        select neighborhood, count(*) as n from read_parquet('{exports / "incidents.parquet"}')
        where lens = 'walk' and has_location and offense_at >= ? and offense_at < ?
          and neighborhood is not null and neighborhood not in ('UNKNOWN', '-', '')
        group by 1
    """, [start, end]).df().set_index("neighborhood").n
    con.close()
    return s


def length_by_neighborhood(coords: list[Pt], nbhd: np.ndarray) -> dict[str, float]:
    """Meters of a route in each neighborhood."""
    out: dict[str, float] = defaultdict(float)
    for pt, step in densify(coords, 25):
        cell = GRID.cell(*pt)
        out[nbhd[cell] if cell >= 0 else "OUTSIDE"] += step
    return dict(out)


# ---------------------------------------------------------------- sampling

def sample_trips(places: pd.DataFrame, n: int, seed: int, start: datetime, end: datetime,
                 walk_share: float = WALK_SHARE) -> pd.DataFrame:
    """`n` synthetic trips. Origins: a random active block (uniform over active cells, then a report
    location in it). Destinations: the active block nearest to a point at a random bearing and a
    straight-line distance drawn uniformly from the mode's bounds. Departures: a random day in
    [start, end) and an hour drawn from HOUR_WEIGHTS for that kind of day."""
    rng = np.random.default_rng(seed)
    xy = np.array([SEATTLE_XY.to_xy(a, b) for a, b in zip(places.lat, places.lng)])
    tree = cKDTree(xy)
    by_cell = places.groupby("cell").indices
    cells = np.array(sorted(by_cell))
    n_walk = int(round(n * walk_share))
    modes = np.array(["walk"] * n_walk + ["bike"] * (n - n_walk))
    rng.shuffle(modes)
    days = (end.date() - start.date()).days
    weights = {k: np.array(v) / sum(v) for k, v in HOUR_WEIGHTS.items()}
    rows = []
    for i, mode in enumerate(modes):
        lo, hi = BOUNDS_M[mode]
        for _ in range(500):
            oi = rng.choice(by_cell[int(rng.choice(cells))])
            d, theta = rng.uniform(lo, hi), rng.uniform(0, 2 * math.pi)
            target = xy[oi] + d * np.array([math.sin(theta), math.cos(theta)])
            dist, di = tree.query(target)
            if dist > SNAP_M:
                continue
            o = (float(places.lat[oi]), float(places.lng[oi]))
            t = (float(places.lat[di]), float(places.lng[di]))
            straight = haversine(o, t)
            if lo <= straight <= hi:
                break
        else:
            raise RuntimeError("could not sample a trip: too few active blocks for these distances")
        day = start + timedelta(days=int(rng.integers(days)))
        dtype = "weekend" if day.isoweekday() >= 6 else "weekday"
        hour = int(rng.choice(24, p=weights[dtype]))
        depart = day.replace(hour=hour, minute=int(rng.integers(60)), second=0, microsecond=0)
        rows.append({"trip_id": i + 1, "mode": mode, "origin_lat": round(o[0], 6), "origin_lng": round(o[1], 6),
                     "dest_lat": round(t[0], 6), "dest_lng": round(t[1], 6), "straight_m": round(straight),
                     "depart": depart.isoformat(timespec="minutes"), "day_type": dtype, "hour": hour})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- actual incidents (backtest)

class FutureIncidents:
    """Located walk-lens reports with a known time in [start, end), for counting along routes."""

    def __init__(self, exports: Path, start: datetime, end: datetime, lens: str = LENS):
        con = duckdb.connect()
        df = con.execute(f"""
            select latitude, longitude, day_of_week, offense_hour
            from read_parquet('{exports / "incidents.parquet"}')
            where lens = ? and has_location and is_time_known and latitude is not null
              and offense_at >= ? and offense_at < ?
        """, [lens, start, end]).df()
        con.close()
        self.start, self.end, self.n = start, end, len(df)
        self.xy = np.array([SEATTLE_XY.to_xy(a, b) for a, b in zip(df.latitude, df.longitude)]).reshape(-1, 2)
        self.dtype = (df.day_of_week.to_numpy() >= 6).astype(int)
        self.hour = df.offense_hour.to_numpy().astype(int)
        self.tree = cKDTree(self.xy) if self.n else None

    def count(self, coords: list[Pt], duration_s: float, depart: datetime, radius_m: float = MATCH_RADIUS_M) -> int:
        """Distinct reports within `radius_m` of the route, on the same kind of day as when the traveller
        passes that point and within an hour of it (the same rule as the app's evidence counts)."""
        if self.tree is None:
            return 0
        steps = densify(coords, 20)
        total = sum(s for _, s in steps)
        if total <= 0:
            return 0
        pts, dts, hours, along = [], [], [], 0.0
        for pt, step in steps:
            at = depart + timedelta(seconds=duration_s * (along + step / 2) / total)
            along += step
            pts.append(SEATTLE_XY.to_xy(*pt))
            dts.append(1 if at.isoweekday() >= 6 else 0)
            hours.append(at.hour)
        found: set[int] = set()
        for k, near in enumerate(self.tree.query_ball_point(np.array(pts), r=radius_m)):
            for j in near:
                if j in found or self.dtype[j] != dts[k]:
                    continue
                if min((self.hour[j] - hours[k]) % 24, (hours[k] - self.hour[j]) % 24) <= 1:
                    found.add(j)
        return len(found)


# ---------------------------------------------------------------- routing

class SimRouter(Router):
    """The app's Router with a full memo (the live and backtest runs share routes) and optional
    throttling for the public servers."""

    def __init__(self, min_interval_s: float = 0.0):
        super().__init__()
        self.min_interval_s = min_interval_s
        self.requests = 0
        self._memo: dict = {}
        self._last = 0.0
        self._tlock = Lock()

    def _throttle(self):
        with self._tlock:
            self.requests += 1
            if self.min_interval_s:
                wait = self._last + self.min_interval_s - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                self._last = time.monotonic()

    def _get(self, url, params=None):
        self._throttle()
        return super()._get(url, params)

    def routes(self, start, end, mode="walk"):
        key = ("r", mode, start, end)
        if key not in self._memo:
            try:
                self._memo[key] = super().routes(start, end, mode)
            except RoutingError as exc:
                self._memo[key] = exc
        found = self._memo[key]
        if isinstance(found, Exception):
            raise found
        return list(found)

    def valhalla_avoiding(self, mode, start, end, avoid):
        key = ("v", mode, start, end, tuple(tuple(r) for r in avoid))
        if key not in self._memo:
            if avoid:
                self._throttle()
            self._memo[key] = super().valhalla_avoiding(mode, start, end, avoid)
        return self._memo[key]


def check_routing() -> dict:
    """Which servers answer, so the summary says what was used."""
    import httpx
    info = {"osrmUrl": config.OSRM_URL, "valhallaUrl": config.VALHALLA_URL,
            "local": all(h in u for u, h in ((config.OSRM_URL, "localhost"), (config.VALHALLA_URL, "localhost")))}
    probe = SimRouter()
    try:
        probe.osrm("walk", [(47.6062, -122.3321), (47.6145, -122.3205)], False)
        probe.osrm("bike", [(47.6062, -122.3321), (47.6145, -122.3205)], False)
        info["osrm"] = True
    except RoutingError as exc:
        info["osrm"], info["osrmError"] = False, str(exc)
    try:
        r = httpx.get(f"{config.VALHALLA_URL}/status", timeout=10, headers={"User-Agent": config.USER_AGENT})
        info["valhalla"] = r.status_code == 200
    except httpx.HTTPError:
        info["valhalla"] = False
    info["local"] = info["local"] or ("localhost" in config.OSRM_URL or "127.0.0.1" in config.OSRM_URL)
    return info


# ---------------------------------------------------------------- one trip

def _route(plan: dict, rid: str) -> dict:
    return next(r for r in plan["routes"] if r["id"] == rid)


def _coords(route: dict) -> list[Pt]:
    return [(lat, lng) for lng, lat in route["geometry"]["coordinates"]]


def plan_metrics(plan: dict, prefix: str = "") -> dict:
    """Fastest vs recommended numbers from one plan_trip answer."""
    fast, rec = _route(plan, plan["fastestId"]), _route(plan, plan["recommendedId"])
    fe, re_ = fast["exposure"], rec["exposure"]
    sources = [r["source"] for r in plan["routes"]]
    drop = 100 * (fe - re_) / fe if fe and re_ is not None and fe > 0 else (0.0 if fe == 0 else None)
    m = {
        "routes": len(plan["routes"]),
        "sources": "|".join(sources),
        "changed": plan["recommendedId"] != plan["fastestId"],
        "fastest_min": round(fast["durationS"] / 60, 2),
        "rec_min": round(rec["durationS"] / 60, 2),
        "extra_min": round((rec["durationS"] - fast["durationS"]) / 60, 2),
        "fastest_km": fast["distanceKm"],
        "rec_km": rec["distanceKm"],
        "fastest_exposure": fe,
        "rec_exposure": re_,
        "exposure_drop_pct": None if drop is None else round(drop, 2),
        "fastest_level": fast["level"],
        "rec_level": rec["level"],
        "fastest_source": fast["source"],
        "rec_source": rec["source"],
        "safer_available": "valhalla-safer" in sources,
        "safer_used": rec["source"] == "valhalla-safer",
        "fastest_evidence": (fast.get("evidence") or {}).get("incidents"),
        "rec_evidence": (rec.get("evidence") or {}).get("incidents"),
    }
    return {prefix + k: v for k, v in m.items()}


def simulate_trip(trip: dict, router, live: RiskModel, past: RiskModel | None, future: FutureIncidents | None,
                  nbhd: np.ndarray | None, safer_detour: bool = True) -> dict:
    start, end = (trip["origin_lat"], trip["origin_lng"]), (trip["dest_lat"], trip["dest_lng"])
    depart = datetime.fromisoformat(trip["depart"])
    row: dict = {"trip_id": trip["trip_id"], "error": None}
    try:
        plan = plan_trip(router, live, start, end, mode=trip["mode"], lens=LENS, depart=depart,
                         preference=PREFERENCE, safer_detour=safer_detour)
    except (RoutingError, TripError) as exc:
        row["error"] = str(exc)
        return row
    row.update(plan_metrics(plan))
    if nbhd is not None:
        row["_nbhd_fastest"] = length_by_neighborhood(_coords(_route(plan, plan["fastestId"])), nbhd)
        row["_nbhd_rec"] = length_by_neighborhood(_coords(_route(plan, plan["recommendedId"])), nbhd)
    if past is not None and future is not None:
        bt = plan_trip(router, past, start, end, mode=trip["mode"], lens=LENS, depart=depart,
                       preference=PREFERENCE, safer_detour=safer_detour)
        row.update(plan_metrics(bt, "bt_"))
        fast, rec = _route(bt, bt["fastestId"]), _route(bt, bt["recommendedId"])
        row["bt_fastest_actual"] = future.count(_coords(fast), fast["durationS"], depart)
        row["bt_rec_actual"] = (row["bt_fastest_actual"] if rec is fast
                                else future.count(_coords(rec), rec["durationS"], depart))
    return row


# ---------------------------------------------------------------- worker processes

_W: dict = {}


def _init_worker(exports: str, cutoff: str, future_end: str, min_interval: float, safer: bool):
    exports_p = Path(exports)
    cut, fend = datetime.fromisoformat(cutoff), datetime.fromisoformat(future_end)
    _W.update(router=SimRouter(min_interval), live=RiskModel(exports_p), past=RiskModel(exports_p, history_end=cut),
              future=FutureIncidents(exports_p, cut, fend), nbhd=cell_neighborhoods(exports_p), safer=safer)


def _run_one(trip: dict) -> dict:
    t0 = time.monotonic()
    row = simulate_trip(trip, _W["router"], _W["live"], _W["past"], _W["future"], _W["nbhd"], _W["safer"])
    row["_seconds"] = time.monotonic() - t0
    row["_requests"] = _W["router"].requests
    row["_pid"] = os.getpid()
    return row


# ---------------------------------------------------------------- statistics

def bootstrap_ci(values, stat=np.mean, n: int = BOOTSTRAP, seed: int = 0, level: float = 0.95):
    """Percentile bootstrap over trips. `values` is an array (or tuple of aligned arrays)."""
    arrays = values if isinstance(values, tuple) else (values,)
    arrays = tuple(np.asarray(a, dtype=float) for a in arrays)
    size = len(arrays[0])
    if size == 0:
        return None, None
    rng = np.random.default_rng(seed)
    stats = np.empty(n)
    for b in range(n):
        idx = rng.integers(0, size, size)
        stats[b] = stat(*(a[idx] for a in arrays))
    lo, hi = np.quantile(stats, [(1 - level) / 2, 1 - (1 - level) / 2])
    return float(lo), float(hi)


def _r(x, nd=1):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), nd)


def live_summary(df: pd.DataFrame) -> dict:
    ch = df[df.changed]
    drop = df.exposure_drop_pct.astype(float)
    out = {
        "trips": int(len(df)),
        "changedPercent": _r(100 * df.changed.mean()),
        "changedTrips": int(df.changed.sum()),
        "avgExposureDropPercentAllTrips": _r(drop.mean()),
        "avgExposureDropPercentWhenChanged": _r(ch.exposure_drop_pct.astype(float).mean()),
        "medianExposureDropPercentWhenChanged": _r(ch.exposure_drop_pct.astype(float).median()),
        "avgExtraMinutesAllTrips": _r(df.extra_min.mean(), 2),
        "avgExtraMinutesWhenChanged": _r(ch.extra_min.mean(), 2),
        "medianExtraMinutesWhenChanged": _r(ch.extra_min.median(), 2),
        "maxExtraMinutes": _r(df.extra_min.max(), 1),
        "avgFastestMinutes": _r(df.fastest_min.mean()),
        "totalExposureDropPercent": _r(100 * (1 - df.rec_exposure.sum() / df.fastest_exposure.sum())),
        "saferDetourAvailablePercent": _r(100 * df.safer_available.mean()),
        "saferDetourUsedPercent": _r(100 * df.safer_used.mean()),
        "saferDetourShareOfChanges": _r(100 * ch.safer_used.mean()) if len(ch) else None,
        "routesPerTrip": _r(df.routes.mean(), 2),
        "recommendedSource": {k: int(v) for k, v in df.rec_source.value_counts().items()},
        "fastestLevel": {k: int(v) for k, v in df.fastest_level.value_counts().items()},
        "recommendedLevel": {k: int(v) for k, v in df.rec_level.value_counts().items()},
        "highToLowerPercent": _r(100 * ((df.fastest_level == "high") & (df.rec_level != "high")).sum()
                                 / max(1, (df.fastest_level == "high").sum())),
        "byMode": {},
    }
    for mode, g in df.groupby("mode"):
        gc = g[g.changed]
        out["byMode"][mode] = {"trips": int(len(g)), "changedPercent": _r(100 * g.changed.mean()),
                               "avgExposureDropPercentAllTrips": _r(g.exposure_drop_pct.astype(float).mean()),
                               "avgExtraMinutesWhenChanged": _r(gc.extra_min.mean(), 2) if len(gc) else None}
    hours = df.assign(night=df.hour.isin([20, 21, 22, 23, 0, 1, 2, 3, 4]))
    out["byTime"] = {("night (8pm-5am)" if k else "day (5am-8pm)"): {"trips": int(len(g)),
                     "changedPercent": _r(100 * g.changed.mean())} for k, g in hours.groupby("night")}
    return out


def backtest_summary(df: pd.DataFrame, cutoff: datetime, future: FutureIncidents, seed: int) -> dict:
    f, r = df.bt_fastest_actual.to_numpy(float), df.bt_rec_actual.to_numpy(float)
    ch = df[df.bt_changed]
    cf, cr = ch.bt_fastest_actual.to_numpy(float), ch.bt_rec_actual.to_numpy(float)
    rel = lambda a, b: 100 * (b.sum() / a.sum() - 1) if a.sum() else float("nan")  # noqa: E731
    ckm_f, ckm_r = ch.bt_fastest_km.to_numpy(float), ch.bt_rec_km.to_numpy(float)
    out = {
        "cutoff": cutoff.date().isoformat(),
        "modelHistory": None,
        "futureWindow": {"from": future.start.date().isoformat(), "to": future.end.date().isoformat(),
                         "walkLensReportsWithKnownTimeAndLocation": int(future.n)},
        "matchRule": f"within {MATCH_RADIUS_M} m of the route, same kind of day, within an hour of passing",
        "trips": int(len(df)),
        "changedTrips": int(len(ch)),
        "changedPercent": _r(100 * df.bt_changed.mean()),
        "allTrips": {
            "fastestIncidentsPerTrip": _r(f.mean(), 3),
            "recommendedIncidentsPerTrip": _r(r.mean(), 3),
            "differencePerTrip": _r((r - f).mean(), 3),
            "differencePerTripCI95": [_r(x, 3) for x in bootstrap_ci(r - f, seed=seed)],
            "relativeChangePercent": _r(rel(f, r)),
            "relativeChangePercentCI95": [_r(x) for x in bootstrap_ci((f, r), stat=rel, seed=seed)],
            "tripsWithAnyIncidentOnFastest": int((f > 0).sum()),
        },
        "changedTripsOnly": {},
    }
    if len(ch):
        share = lambda a, b: 100 * (b < a).mean()  # noqa: E731
        net = lambda a, b: 100 * ((b < a).mean() - (b > a).mean())  # noqa: E731
        out["changedTripsOnly"] = {
            "fastestIncidentsPerTrip": _r(cf.mean(), 3),
            "recommendedIncidentsPerTrip": _r(cr.mean(), 3),
            "fastestIncidentsPerTripCI95": [_r(x, 3) for x in bootstrap_ci(cf, seed=seed)],
            "recommendedIncidentsPerTripCI95": [_r(x, 3) for x in bootstrap_ci(cr, seed=seed)],
            "differencePerTrip": _r((cr - cf).mean(), 3),
            "differencePerTripCI95": [_r(x, 3) for x in bootstrap_ci(cr - cf, seed=seed)],
            "relativeChangePercent": _r(rel(cf, cr)),
            "relativeChangePercentCI95": [_r(x) for x in bootstrap_ci((cf, cr), stat=rel, seed=seed)],
            "fewerPercent": _r(100 * (cr < cf).mean()),
            "fewerPercentCI95": [_r(x) for x in bootstrap_ci((cf, cr), stat=share, seed=seed)],
            "samePercent": _r(100 * (cr == cf).mean()),
            "morePercent": _r(100 * (cr > cf).mean()),
            "netFewerMinusMorePercent": _r(net(cf, cr)),
            "netFewerMinusMorePercentCI95": [_r(x) for x in bootstrap_ci((cf, cr), stat=net, seed=seed)],
            "fastestIncidentsPerKm": _r(cf.sum() / ckm_f.sum(), 3),
            "recommendedIncidentsPerKm": _r(cr.sum() / ckm_r.sum(), 3),
            "avgExtraMinutes": _r(ch.bt_extra_min.mean(), 2),
            "predictedExposureDropPercent": _r(ch.bt_exposure_drop_pct.astype(float).mean()),
        }
    out["allTrips"]["fewerPercent"] = _r(100 * (r < f).mean())
    out["allTrips"]["morePercent"] = _r(100 * (r > f).mean())
    out["allTrips"]["samePercent"] = _r(100 * (r == f).mean())
    # Is the model itself predictive? Rank of predicted exposure vs actual future incidents (fastest routes).
    from scipy.stats import spearmanr
    pe = df.bt_fastest_exposure.astype(float).to_numpy()
    ok = ~np.isnan(pe)
    if ok.sum() > 10:
        rho = spearmanr(pe[ok], f[ok]).statistic
        q = pd.qcut(pd.Series(pe[ok]).rank(method="first"), 5, labels=False)
        by_q = pd.Series(f[ok]).groupby(q.to_numpy()).mean()
        out["modelValidity"] = {
            "spearmanPredictedVsActual": _r(rho, 3),
            "actualIncidentsPerTripByPredictedQuintile": [_r(v, 3) for v in by_q.tolist()],
        }
    return out


def crime_tiers(walk_reports: pd.Series) -> dict[str, str]:
    """high / middle / low: thirds of neighborhoods ranked by walk-lens reports."""
    ranked = walk_reports.sort_values(ascending=False, kind="stable")
    k = len(ranked)
    return {n: ("high" if i < k / 3 else "middle" if i < 2 * k / 3 else "low") for i, n in enumerate(ranked.index)}


def fairness_summary(df: pd.DataFrame, walk_reports: pd.Series, seed: int) -> dict:
    fast_km: Counter = Counter()
    rec_km: Counter = Counter()
    for a, b in zip(df._nbhd_fastest, df._nbhd_rec):
        fast_km.update({k: v / 1000 for k, v in a.items()})
        rec_km.update({k: v / 1000 for k, v in b.items()})
    names = sorted(set(fast_km) | set(rec_km))
    tf, tr = sum(fast_km.values()), sum(rec_km.values())
    table = pd.DataFrame({
        "neighborhood": names,
        "fastest_km": [fast_km.get(n, 0.0) for n in names],
        "rec_km": [rec_km.get(n, 0.0) for n in names],
    })
    table["delta_km"] = table.rec_km - table.fastest_km
    table["fastest_share"] = 100 * table.fastest_km / tf
    table["rec_share"] = 100 * table.rec_km / tr
    table["delta_share_pp"] = table.rec_share - table.fastest_share
    table["walk_reports_12m"] = table.neighborhood.map(walk_reports).fillna(0).astype(int)
    table = table.sort_values("delta_km")
    avoided = table[table.delta_km < 0]
    total_avoided = -avoided.delta_km.sum()
    top3 = -avoided.delta_km.head(3).sum() / total_avoided * 100 if total_avoided else None
    top5 = -avoided.delta_km.head(5).sum() / total_avoided * 100 if total_avoided else None

    # crime level of the origin neighborhood: terciles of neighborhoods by walk-lens reports
    tier = crime_tiers(walk_reports)
    d = df.assign(tier=df.origin_neighborhood.map(tier).fillna("low"))
    tiers = {}
    for t in ("high", "middle", "low"):
        g = d[d.tier == t]
        if g.empty:
            continue
        gc = g[g.changed]
        tiers[t] = {
            "trips": int(len(g)),
            "changedPercent": _r(100 * g.changed.mean()),
            "changedPercentCI95": [_r(x) for x in bootstrap_ci(g.changed.to_numpy(float) * 100, seed=seed)],
            "avgExtraMinutesAllTrips": _r(g.extra_min.mean(), 2),
            "avgExtraMinutesAllTripsCI95": [_r(x, 2) for x in bootstrap_ci(g.extra_min.to_numpy(float), seed=seed)],
            "avgExtraMinutesWhenChanged": _r(gc.extra_min.mean(), 2) if len(gc) else None,
            "avgExposureDropPercentAllTrips": _r(g.exposure_drop_pct.astype(float).mean()),
            "fastestRouteHighLevelPercent": _r(100 * (g.fastest_level == "high").mean()),
            "recommendedRouteHighLevelPercent": _r(100 * (g.rec_level == "high").mean()),
            "stillHighWhenFastestHighPercent": _r(100 * (g[g.fastest_level == "high"].rec_level == "high").mean())
            if (g.fastest_level == "high").any() else None,
        }
    high_names = {n for n, t in tier.items() if t == "high"}
    hf = table[table.neighborhood.isin(high_names)].fastest_km.sum()
    hr = table[table.neighborhood.isin(high_names)].rec_km.sum()
    changed_by_origin = d[d.changed].origin_neighborhood.value_counts()
    trips_by_origin = d.origin_neighborhood.value_counts()
    top_origin = changed_by_origin.head(5)
    return {
        "neighborhoods": int(len(names)),
        "mostAvoided": [{"neighborhood": r.neighborhood, "kmLess": _r(-r.delta_km, 1),
                         "shareFastestPercent": _r(r.fastest_share, 2), "shareRecommendedPercent": _r(r.rec_share, 2),
                         "walkReports12m": int(r.walk_reports_12m)} for r in avoided.head(8).itertuples()],
        "mostGained": [{"neighborhood": r.neighborhood, "kmMore": _r(r.delta_km, 1),
                        "shareFastestPercent": _r(r.fastest_share, 2), "shareRecommendedPercent": _r(r.rec_share, 2),
                        "walkReports12m": int(r.walk_reports_12m)}
                       for r in table[table.delta_km > 0].sort_values("delta_km", ascending=False).head(5).itertuples()],
        "kmAvoidedTotal": _r(total_avoided, 1),
        "top3ShareOfAvoidedKmPercent": _r(top3),
        "top5ShareOfAvoidedKmPercent": _r(top5),
        "highCrimeNeighborhoodCount": len(high_names),
        "highCrimeShareOfRouteKm": {"fastestPercent": _r(100 * hf / tf), "recommendedPercent": _r(100 * hr / tr)},
        "byOriginCrimeLevel": tiers,
        "changedTripsByOrigin": [{"neighborhood": n, "changedTrips": int(c), "trips": int(trips_by_origin[n]),
                                  "changedPercent": _r(100 * c / trips_by_origin[n])} for n, c in top_origin.items()],
        "_table": table,
    }


# ---------------------------------------------------------------- main

def window(exports: Path) -> tuple[datetime, datetime]:
    path = exports / "analysis_window.parquet"
    if path.exists():
        s, e = duckdb.connect().execute(f"select window_start, window_end from read_parquet('{path}')").fetchone()
        return s, e
    return datetime(2025, 11, 1), datetime(2026, 11, 1)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--trips", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--out", type=Path, default=OUTPUT)
    ap.add_argument("--no-charts", action="store_true")
    args = ap.parse_args(argv)

    exports = config.app_exports()
    cutoff, future_end = window(exports)
    args.out.mkdir(parents=True, exist_ok=True)
    routing = check_routing()
    if not routing["osrm"]:
        print(f"OSRM at {config.OSRM_URL} did not answer: {routing.get('osrmError')}", file=sys.stderr)
        return 2
    min_interval = 0.0 if routing["local"] else 1.0
    workers = args.workers if routing["local"] else 1
    safer = bool(routing["valhalla"])
    print(f"routing: OSRM {config.OSRM_URL} ({'local' if routing['local'] else 'public, throttled 1 req/s'}), "
          f"Valhalla {'on' if safer else 'off'} at {config.VALHALLA_URL}; {workers} workers")

    places = load_places(exports)
    trips = sample_trips(places, args.trips, args.seed, cutoff, future_end)
    trips.to_csv(args.out / "sample.csv", index=False)
    print(f"sampled {len(trips)} trips from {places.cell.nunique()} active blocks -> {args.out / 'sample.csv'}")

    t0 = time.monotonic()
    rows = []
    init = (str(exports), cutoff.isoformat(), future_end.isoformat(), min_interval, safer)
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=init) as pool:
        for i, row in enumerate(pool.map(_run_one, trips.to_dict("records"), chunksize=4), 1):
            rows.append(row)
            if i % 50 == 0 or i == len(trips):
                print(f"  {i}/{len(trips)} trips, {time.monotonic() - t0:.0f}s", flush=True)
    elapsed = time.monotonic() - t0

    per_worker: dict[int, int] = {}
    for r in rows:  # each worker's count is cumulative: its largest value is its total
        per_worker[r["_pid"]] = max(per_worker.get(r["_pid"], 0), r["_requests"])
    requests = sum(per_worker.values())
    res = trips.merge(pd.DataFrame(rows), on="trip_id")
    nbhd = cell_neighborhoods(exports)
    res["origin_neighborhood"] = [nbhd[GRID.cell(a, b)] for a, b in zip(res.origin_lat, res.origin_lng)]
    ok = res[res.error.isna()].copy()
    for col in ("changed", "safer_available", "safer_used", "bt_changed"):
        ok[col] = ok[col].astype(bool)

    live = RiskModel(exports)
    past = RiskModel(exports, history_end=cutoff)
    future = FutureIncidents(exports, cutoff, future_end)
    walk_reports = neighborhood_walk_reports(exports, cutoff, future_end)
    fair = fairness_summary(ok, walk_reports, args.seed)
    table = fair.pop("_table")
    bt = backtest_summary(ok, cutoff, future, args.seed)
    bt["modelHistory"] = {"from": past.history_start.date().isoformat(), "to": past.window_end.date().isoformat(),
                          "years": round(past.years, 2)}
    summary = {
        "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "seed": args.seed,
        "tripsRequested": args.trips,
        "tripsRouted": int(len(ok)),
        "tripsFailed": int(res.error.notna().sum()),
        "failures": {k: int(v) for k, v in res.error.dropna().value_counts().items()},
        "runSeconds": round(elapsed),
        "routing": {**routing, "saferDetour": safer, "requests": requests,
                    "osmExtract": "BBBike Seattle extract (OpenStreetMap contributors, ODbL)"},
        "settings": {"preference": PREFERENCE, "lens": LENS, "walkShare": WALK_SHARE,
                     "boundsM": BOUNDS_M, "minCellReports": MIN_CELL_REPORTS, "matchRadiusM": MATCH_RADIUS_M},
        "liveModel": {"history": live.meta()["history"], "version": live.meta()["model"]},
        "sample": {
            "walkTrips": int((trips["mode"] == "walk").sum()), "bikeTrips": int((trips["mode"] == "bike").sum()),
            "weekdayPercent": _r(100 * (trips.day_type == "weekday").mean()),
            "hoursCovered": int(trips.hour.nunique()),
            "nightPercent": _r(100 * trips.hour.isin([20, 21, 22, 23, 0, 1, 2, 3, 4]).mean()),
            "medianStraightKm": {m: _r(g.straight_m.median() / 1000, 2) for m, g in trips.groupby("mode")},
            "activeBlocks": int(places.cell.nunique()),
            "originNeighborhoods": int(res.origin_neighborhood.nunique()),
        },
        "live": live_summary(ok),
        "backtest": bt,
        "fairness": fair,
    }
    # trips.csv carries the origin's crime level rather than neighborhood names (those are in
    # neighborhood_shift.csv, which is rebuilt on every run and not committed)
    res["origin_crime_level"] = res.origin_neighborhood.map(crime_tiers(walk_reports)).fillna("low")
    keep = [c for c in res.columns if not c.startswith("_") and c != "origin_neighborhood"]
    res[keep].to_csv(args.out / "trips.csv", index=False)
    table.round(3).to_csv(args.out / "neighborhood_shift.csv", index=False)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    print(f"wrote {args.out / 'trips.csv'} and summary.json ({elapsed:.0f}s)")
    if not args.no_charts:
        from eval import report  # noqa: PLC0415
        report.charts(ok, summary, table, args.out)
        report.results_md(summary, args.out)
        print(f"wrote charts and {args.out / 'RESULTS.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
