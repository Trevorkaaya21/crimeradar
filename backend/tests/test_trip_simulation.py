"""The 1,000-trip simulation: sampling, metrics and the backtest count (all offline, synthetic data)."""

from __future__ import annotations

from datetime import datetime

import duckdb
import numpy as np
import pandas as pd
import pytest

from app.geo import in_seattle, line_length
from app.scoring import riskmodel, service
from eval import trip_simulation as ts

from .conftest import HOT, WINDOW_END, WINDOW_START, FakeRouter, straight_route

SAT_9PM = datetime(2026, 11, 28, 21, 0)
A, B = (47.6040, -122.3422), (47.6150, -122.3422)
THROUGH = [A, HOT, B]
AROUND = [A, (47.6040, -122.3330), (47.6150, -122.3330), B]


# ---- RiskModel with a custom history end

def test_risk_model_history_end_uses_only_earlier_incidents(exports_dir):
    past = riskmodel.RiskModel(exports_dir, history_end=WINDOW_START)
    assert past.window_end == WINDOW_START and past.data_as_of == WINDOW_START
    # the synthetic data starts in Nov 2024, so history starts at the first incident, not two years back
    first = duckdb.connect().execute(
        f"select min(offense_at) from read_parquet('{exports_dir / 'incidents.parquet'}')").fetchone()[0]
    assert past.history_start == first
    assert past.years == pytest.approx((WINDOW_START - first).days / 365.25)
    located = duckdb.connect().execute(f"""
        select count(*) from read_parquet('{exports_dir / 'incidents.parquet'}')
        where lens = 'walk' and has_location and offense_at >= ? and offense_at < ?""", [first, WINDOW_START]).fetchone()[0]
    # blurring keeps the total (apart from the city edge), so rate x years recovers the incidents used
    assert past.lens("walk").rate_year.sum() * past.years == pytest.approx(located, rel=0.02)
    # evidence comes only from the 12 months before the cutoff, so it is a subset of the live model's cells' data
    assert past.window_start == datetime(2024, 11, 1)
    assert sum(len(v) for v in past.lens("walk").recent.values()) > 0
    live = riskmodel.RiskModel(exports_dir)
    # the live model runs up to 14 days before the data was published (2026-11-27 in the fixture)
    assert live.window_end == datetime(2026, 11, 13) and live.meta()["history"]["years"] == 2.0


# ---- sampling

def test_sampling_is_reproducible_and_within_bounds(exports_dir):
    places = ts.load_places(exports_dir, min_reports=1)
    one = ts.sample_trips(places, 60, 3, WINDOW_START, WINDOW_END)
    two = ts.sample_trips(places, 60, 3, WINDOW_START, WINDOW_END)
    pd.testing.assert_frame_equal(one, two)
    assert not one.equals(ts.sample_trips(places, 60, 4, WINDOW_START, WINDOW_END))
    assert (one["mode"] == "walk").sum() == 48 and (one["mode"] == "bike").sum() == 12
    for r in one.itertuples():
        lo, hi = ts.BOUNDS_M[r.mode]
        assert lo <= r.straight_m <= hi
        assert in_seattle(r.origin_lat, r.origin_lng) and in_seattle(r.dest_lat, r.dest_lng)
        when = datetime.fromisoformat(r.depart)
        assert WINDOW_START <= when < WINDOW_END and when.hour == r.hour
        assert r.day_type == ("weekend" if when.isoweekday() >= 6 else "weekday")
    # every trip end is a real report location from the sampling frame
    pts = set(zip(places.lat.round(6), places.lng.round(6)))
    assert all((r.dest_lat, r.dest_lng) in pts for r in one.itertuples())


def test_places_keep_only_active_cells(exports_dir):
    busy = ts.load_places(exports_dir, min_reports=50)
    assert riskmodel.GRID.cell(*HOT) in set(busy.cell)
    assert busy.groupby("cell").reports.sum().min() >= 50


# ---- metrics on a tiny known case

def test_plan_metrics_on_a_known_detour(model):
    router = FakeRouter([straight_route(THROUGH, 5), straight_route(AROUND, 6)])
    plan = service.plan_trip(router, model, A, B, depart=SAT_9PM, safer_detour=False)
    m = ts.plan_metrics(plan)
    through = model.route_exposure(THROUGH, 300, SAT_9PM)["exposure"]
    around = model.route_exposure(AROUND, 360, SAT_9PM)["exposure"]
    assert m["changed"] and m["routes"] == 2
    assert m["fastest_min"] == 5.0 and m["rec_min"] == 6.0 and m["extra_min"] == 1.0
    assert m["fastest_exposure"] == through and m["rec_exposure"] == around
    assert m["exposure_drop_pct"] == pytest.approx(100 * (through - around) / through, abs=0.01)
    assert not m["safer_available"] and not m["safer_used"] and m["sources"] == "osrm|osrm"
    assert m["fastest_level"] == "high"

    # only one route: nothing to change, and the prefix names every field
    one = ts.plan_metrics(service.plan_trip(FakeRouter([straight_route(THROUGH, 5)]), model, A, B,
                                            depart=SAT_9PM, safer_detour=False), "bt_")
    assert set(one) == {"bt_" + k for k in m}
    assert not one["bt_changed"] and one["bt_extra_min"] == 0 and one["bt_exposure_drop_pct"] == 0


def test_plan_metrics_marks_the_safer_detour(model):
    safer = straight_route(AROUND, 6, source="valhalla-safer")
    router = FakeRouter([straight_route(THROUGH, 5)], safer=safer)
    m = ts.plan_metrics(service.plan_trip(router, model, A, B, depart=SAT_9PM))
    assert m["safer_available"] and m["safer_used"] and m["rec_source"] == "valhalla-safer"


# ---- backtest counting

def _incident(lat, lng, when, lens="walk", known=True):
    return {"latitude": lat, "longitude": lng, "offense_at": when, "day_of_week": when.isoweekday(),
            "offense_hour": when.hour, "lens": lens, "has_location": True, "is_time_known": known}


def test_future_incidents_counts_only_matching_reports(tmp_path):
    # Route straight north along one street, Saturday 9:00pm, 12 minutes (passes everything at 9pm).
    lng = -122.3422
    rows = [
        _incident(47.6060, lng, datetime(2026, 3, 7, 21, 30)),            # on route, Saturday 9pm: yes
        _incident(47.6080, lng + 0.0005, datetime(2026, 5, 10, 22, 5)),   # ~38 m east, Sunday 10pm: yes
        _incident(47.6100, lng, datetime(2026, 6, 13, 20, 0)),            # Saturday 8pm (an hour earlier): yes
        _incident(47.6070, lng, datetime(2026, 3, 9, 21, 0)),             # Monday: wrong kind of day
        _incident(47.6090, lng, datetime(2026, 3, 7, 18, 0)),             # 3 hours off
        _incident(47.6110, lng + 0.0015, datetime(2026, 3, 7, 21, 0)),    # ~113 m away
        _incident(47.6060, lng, datetime(2025, 10, 4, 21, 0)),            # before the window
        _incident(47.6060, lng, datetime(2026, 3, 7, 0, 0), known=False),  # time unknown
        _incident(47.6060, lng, datetime(2026, 3, 7, 21, 0), lens="park"),  # another lens
    ]
    pd.DataFrame(rows).to_parquet(tmp_path / "incidents.parquet")
    future = ts.FutureIncidents(tmp_path, WINDOW_START, WINDOW_END)
    assert future.n == 6  # walk lens, located, known time, in the window
    route = [A, B]
    assert future.count(route, 12 * 60, SAT_9PM) == 3
    # a Tuesday morning trip on the same street matches none of them
    assert future.count(route, 12 * 60, datetime(2026, 11, 24, 9, 0)) == 0
    # a wider radius picks up the report 113 m away
    assert future.count(route, 12 * 60, SAT_9PM, radius_m=150) == 4


def test_simulate_trip_runs_the_backtest(exports_dir, model):
    past = riskmodel.RiskModel(exports_dir, history_end=WINDOW_START)
    future = ts.FutureIncidents(exports_dir, WINDOW_START, WINDOW_END)
    nbhd = ts.cell_neighborhoods(exports_dir)
    router = FakeRouter([straight_route(THROUGH, 5), straight_route(AROUND, 6)])
    trip = {"trip_id": 1, "mode": "walk", "origin_lat": A[0], "origin_lng": A[1], "dest_lat": B[0], "dest_lng": B[1],
            "depart": SAT_9PM.isoformat(timespec="minutes")}
    row = ts.simulate_trip(trip, router, model, past, future, nbhd, safer_detour=False)
    assert row["error"] is None and row["changed"] and row["bt_changed"]
    # the hot spot keeps producing night-time walk crime after the cutoff, so the detour passes fewer
    assert row["bt_fastest_actual"] > row["bt_rec_actual"] >= 0
    assert sum(row["_nbhd_fastest"].values()) == pytest.approx(line_length(THROUGH), rel=0.01)
    assert set(row["_nbhd_rec"]) == {"DOWNTOWN COMMERCIAL"}

    outside = dict(trip, origin_lat=40.0, origin_lng=-100.0)
    assert "Seattle" in ts.simulate_trip(outside, router, model, past, future, nbhd)["error"]


def test_bootstrap_ci():
    assert ts.bootstrap_ci(np.full(20, 2.0), n=200) == (2.0, 2.0)
    lo, hi = ts.bootstrap_ci(np.arange(100.0), n=500, seed=1)
    assert lo < 49.5 < hi and hi - lo < 25
    assert ts.bootstrap_ci(np.array([])) == (None, None)
