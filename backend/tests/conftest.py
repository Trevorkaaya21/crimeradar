"""Shared fixtures: a small synthetic incidents.parquet (no download needed) and a fake router."""

from __future__ import annotations

import random
from datetime import datetime, timedelta

import pandas as pd
import pytest

from app.scoring import riskmodel
from app.scoring.routing import Route

# A "hot" block near Pike Place: lots of walk-lens crime at night. Elsewhere: a little, spread out.
HOT = (47.6097, -122.3422)
WINDOW_START, WINDOW_END = datetime(2025, 11, 1), datetime(2026, 11, 1)


def _rows(seed: int = 7) -> list[dict]:
    rnd = random.Random(seed)
    rows, i = [], 0

    def add(lat, lng, when, lens, offense, located=True):
        nonlocal i
        i += 1
        rows.append({
            "offense_id": f"x{i}", "offense_at": when, "offense_day": when.date(), "offense_hour": when.hour,
            "day_of_week": when.isoweekday(), "day_name": when.strftime("%A"), "is_time_known": when.hour != 0 or when.minute != 0,
            "is_night": when.hour >= 20 or when.hour < 5, "lens": lens, "offense": offense,
            "crime_against": "PERSON", "offense_category": "VIOLENT CRIME", "neighborhood": "DOWNTOWN COMMERCIAL",
            "precinct": "West", "beat": "M1", "latitude": lat if located else None, "longitude": lng if located else None,
            "has_location": located, "is_location_redacted": not located, "report_lag_days": 1.0,
        })

    start = datetime(2024, 11, 1)
    for _ in range(1500):  # hot spot, mostly 8pm-midnight
        when = start + timedelta(days=rnd.randrange(730), hours=rnd.choice([20, 21, 22, 23, 21, 22]), minutes=rnd.randrange(1, 60))
        add(HOT[0] + rnd.uniform(-0.0006, 0.0006), HOT[1] + rnd.uniform(-0.0006, 0.0006), when, "walk",
            rnd.choice(["Robbery", "Simple Assault", "Aggravated Assault"]))
    for _ in range(3000):  # background across the city
        when = start + timedelta(days=rnd.randrange(730), hours=rnd.randrange(24), minutes=rnd.randrange(1, 60))
        lens = rnd.choice(["walk", "park", "park", "home", "other"])
        add(rnd.uniform(47.50, 47.73), rnd.uniform(-122.43, -122.25), when, lens,
            {"walk": "Simple Assault", "park": "Theft From Motor Vehicle", "home": "Burglary/Breaking & Entering",
             "other": "Shoplifting"}[lens])
    for _ in range(400):  # redacted walk-lens reports
        add(None, None, start + timedelta(days=rnd.randrange(730), hours=21), "walk", "Rape", located=False)
    return rows


@pytest.fixture(scope="session")
def exports_dir(tmp_path_factory):
    path = tmp_path_factory.mktemp("exports")
    pd.DataFrame(_rows()).to_parquet(path / "incidents.parquet")
    pd.DataFrame([{"window_start": WINDOW_START, "window_end": WINDOW_END,
                   "data_as_of": datetime(2026, 11, 27, 23, 0)}]).to_parquet(path / "analysis_window.parquet")
    return path


@pytest.fixture
def model(exports_dir, monkeypatch):
    monkeypatch.setenv("CRIMERADAR_APP_EXPORTS", str(exports_dir))
    riskmodel.reset()
    yield riskmodel.get_model()
    riskmodel.reset()


def straight_route(points, minutes, source="osrm"):
    """A route through the given (lat, lng) points taking `minutes`."""
    from app.geo import line_length
    return Route(list(points), minutes * 60, line_length(points), [{"instruction": "Head north", "distanceM": 10,
                                                                    "lat": points[0][0], "lng": points[0][1]}], source)


class FakeRouter:
    """Returns fixed routes; records calls. `safer` is what valhalla_avoiding returns."""

    def __init__(self, routes, safer=None):
        self._routes, self.safer, self.avoid_calls = routes, safer, []

    def routes(self, start, end, mode="walk"):
        return list(self._routes)

    def valhalla_avoiding(self, mode, start, end, avoid):
        self.avoid_calls.append(avoid)
        return self.safer
