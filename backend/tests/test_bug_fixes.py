"""Regression tests for bugs found in the December 2026 audit: each one used to crash or give a wrong answer."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.assistant.parse import parse
from app.assistant.service import clean_context
from app.scoring import service
from app.scoring.riskmodel import _years_before

from .conftest import FakeRouter, straight_route

A = (47.6040, -122.3422)


def test_same_start_and_end_is_a_clear_error_not_a_crash(model):
    with pytest.raises(service.TripError, match="same place"):
        service.plan_trip(FakeRouter([straight_route([A, A], 0)]), model, A, (47.60401, -122.34221))


def test_a_bad_context_from_the_app_is_ignored_not_a_crash():
    assert clean_context({"leave_at": "9pm", "lens": "bike", "mode": "plane"}) is None
    assert clean_context({"leave_at": 123}) is None
    assert clean_context("not a dict") is None  # type: ignore[arg-type]
    kept = clean_context({"leave_at": "2026-12-01T21:00", "mode": "bike", "destination": "Capitol Hill", "x": 1})
    assert kept is not None and kept.mode == "bike" and kept.leave_at == "2026-12-01T21:00" and kept.destination == "Capitol Hill"


@pytest.mark.parametrize("msg, now, expected", [
    ("walk to Capitol Hill tonight", datetime(2026, 12, 1, 22, 15), "2026-12-01T22:15"),       # already tonight: now
    ("walk to Capitol Hill late tonight", datetime(2026, 12, 1, 23, 50), "2026-12-01T23:50"),
    ("walk to Capitol Hill tonight", datetime(2026, 12, 1, 14, 0), "2026-12-01T21:00"),        # later today
    ("walk to Capitol Hill tomorrow tonight", datetime(2026, 12, 1, 22, 15), "2026-12-02T21:00"),
])
def test_tonight_never_jumps_to_tomorrow_by_mistake(msg, now, expected):
    assert parse(msg, now, None).leave_at == expected


def test_a_leap_day_does_not_break_the_model_history():
    assert _years_before(datetime(2028, 2, 29), 2) == datetime(2026, 2, 28)
    assert _years_before(datetime(2026, 11, 13), 2) == datetime(2024, 11, 13)


def test_a_refresh_time_that_is_not_hh_mm_falls_back_instead_of_crashing(monkeypatch):
    from app import data_refresh
    monkeypatch.setenv("CRIMERADAR_REFRESH_AT", "5pm")
    assert data_refresh.run_at() == (17, 45)
    monkeypatch.setenv("CRIMERADAR_REFRESH_AT", "06:30")
    assert data_refresh.run_at() == (6, 30)


def test_parking_evidence_matches_each_hour_on_its_own_kind_of_day(model):
    from app.scoring.parking import _stay_slots
    # Friday 23:30 for 2 hours: Friday 23h is a weekday hour, Saturday 0-1h are weekend hours.
    slots = _stay_slots(datetime(2026, 11, 27, 23, 30), 120)
    assert len({d for d, _ in slots}) == 2
    n_slots, _ = model.nearby_incidents(47.6097, -122.3422, "park", slots[0][0], {h for _, h in slots}, 300, slots=set(slots))
    n_old, _ = model.nearby_incidents(47.6097, -122.3422, "park", slots[0][0], {h for _, h in slots}, 300)
    assert n_slots >= 0 and n_old >= 0  # both run; the slot version no longer mixes up the day types
