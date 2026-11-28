from datetime import date

import pandas as pd
import pytest

from pipeline import config, ingest
from pipeline.socrata import SocrataClient, SocrataError

TODAY = date(2026, 11, 27)
START = date(2024, 1, 1)
WINDOW = date(2026, 8, 29)  # TODAY minus 90 days


def row(offense_id, offense_date, report_date_time=None, **extra):
    return {"offense_id": offense_id, "offense_date": offense_date, "report_date_time": report_date_time or offense_date, **extra}


def frame(rows):
    return ingest.to_frame(rows, "2026-11-27T00:00:00+00:00")


def test_dates_and_where_clauses():
    assert ingest.history_start(TODAY, 2) == START
    assert ingest.window_start(TODAY, 90) == WINDOW
    assert ingest.full_where(START) == "offense_date >= '2024-01-01T00:00:00'"
    assert ingest.window_where(START, WINDOW) == (
        "offense_date >= '2024-01-01T00:00:00' AND "
        "(offense_date >= '2026-08-29T00:00:00' OR report_date_time >= '2026-08-29T00:00:00')"
    )


def test_merge_replaces_window_and_keeps_older_rows():
    existing = frame([
        row("1", "2025-03-01T10:00:00.000"),                               # old, outside window: kept
        row("2", "2026-10-01T10:00:00.000"),                               # in window, gone upstream: dropped
        row("3", "2026-10-02T10:00:00.000", offense_category="OLD"),       # in window, corrected upstream
        row("4", "2023-06-01T10:00:00.000"),                               # older than history start: pruned
    ])
    fresh = frame([
        row("3", "2026-10-02T10:00:00.000", offense_category="NEW"),
        row("5", "2025-01-15T09:00:00.000", "2026-11-20T09:00:00.000"),   # old offense, reported late
    ])
    merged = ingest.merge_window(existing, fresh, START, WINDOW)
    assert list(merged["offense_id"]) == ["1", "3", "5"]
    assert merged.loc[merged["offense_id"] == "3", "offense_category"].item() == "NEW"


def test_in_window_handles_missing_report_date():
    f = frame([row("1", "2026-09-01T00:00:00.000"), row("2", "2025-01-01T00:00:00.000")])
    f.loc[0, "report_date_time"] = pd.NA
    assert list(ingest.in_window(f, WINDOW)) == [True, False]


@pytest.mark.parametrize(
    "state, bronze_exists, updated, force, expected",
    [
        ({}, False, 100, False, ingest.FULL),
        ({"years_back": 2, "last_full_refresh": "2026-11-25", "source_updated_at": 100}, True, 100, True, ingest.FULL),
        ({"years_back": 3, "last_full_refresh": "2026-11-25", "source_updated_at": 100}, True, 100, False, ingest.FULL),
        ({"years_back": 2, "last_full_refresh": "2026-11-19", "source_updated_at": 100}, True, 100, False, ingest.FULL),
        ({"years_back": 2, "last_full_refresh": "2026-11-25", "source_updated_at": 100}, True, 100, False, ingest.SKIP),
        ({"years_back": 2, "last_full_refresh": "2026-11-25", "source_updated_at": 100}, True, 200, False, ingest.WINDOW),
    ],
)
def test_choose_plan(state, bronze_exists, updated, force, expected):
    assert ingest.choose_plan(state, bronze_exists, updated, TODAY, 2, 90, force).mode == expected


class FakeResponse:
    def __init__(self, status, payload):
        self.status_code, self._payload, self.text = status, payload, str(payload)

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(params)
        return self.responses.pop(0)


def test_fetch_pages_until_a_short_page_and_retries_rate_limits():
    session = FakeSession([
        FakeResponse(200, [{"offense_id": "1"}, {"offense_id": "2"}]),
        FakeResponse(429, {"message": "slow down"}),
        FakeResponse(200, [{"offense_id": "3"}]),
    ])
    client = SocrataClient(session=session, page_size=2, sleep=lambda s: None)
    pages = list(client.fetch("1=1", ["offense_id"]))
    assert [len(p) for p in pages] == [2, 1]
    assert [c["$offset"] for c in session.calls] == [0, 2, 2]


def test_fetch_raises_on_bad_request():
    client = SocrataClient(session=FakeSession([FakeResponse(400, {"message": "bad query"})]), sleep=lambda s: None)
    with pytest.raises(SocrataError):
        list(client.fetch("nonsense", ["offense_id"]))


class FakeClient:
    def __init__(self, updated_at, rows):
        self.updated_at, self.rows, self.wheres = updated_at, rows, []

    def dataset_updated_at(self):
        return self.updated_at

    def fetch(self, where, columns):
        self.wheres.append(where)
        yield self.rows


def test_run_full_then_skip_then_window(tmp_path, monkeypatch):
    monkeypatch.setenv("CRIMERADAR_DATA_DIR", str(tmp_path))
    quiet = lambda *_: None

    first = ingest.run(client=FakeClient(1, [row("1", "2025-02-01T00:00:00.000"), row("2", "2026-10-01T00:00:00.000")]),
                       today=TODAY, log=quiet)
    assert first["mode"] == ingest.FULL and first["rows"] == 2

    assert ingest.run(client=FakeClient(1, []), today=TODAY, log=quiet)["mode"] == ingest.SKIP

    window_client = FakeClient(2, [row("3", "2026-11-26T00:00:00.000")])
    third = ingest.run(client=window_client, today=TODAY, log=quiet)
    assert third["mode"] == ingest.WINDOW
    assert "report_date_time >=" in window_client.wheres[0]
    stored = pd.read_parquet(config.bronze_path())
    assert list(stored["offense_id"]) == ["1", "3"]  # row 2 left the source, row 3 is new


def test_run_keeps_repeated_ids_but_drops_exact_copies(tmp_path, monkeypatch):
    monkeypatch.setenv("CRIMERADAR_DATA_DIR", str(tmp_path))
    rows = [
        row("7", "2026-10-01T00:00:00.000", shooting_type_group="Shots Fired"),
        row("7", "2026-10-01T00:00:00.000", shooting_type_group="Shooting (Non-Fatal Injury)"),
        row("8", "2026-10-02T00:00:00.000"),
        row("8", "2026-10-02T00:00:00.000"),
    ]
    result = ingest.run(client=FakeClient(1, rows), today=TODAY, log=lambda *_: None)
    assert result["rows"] == 3
