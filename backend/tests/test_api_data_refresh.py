"""Daily crime-data refresh: schedule, steps, failure handling and the status endpoint (offline)."""

from __future__ import annotations

import subprocess
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app import data_refresh
from app.main import app


def test_schedule(monkeypatch):
    monkeypatch.setenv("CRIMERADAR_REFRESH_AT", "17:45")
    assert data_refresh.next_run(datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)) == \
        datetime(2026, 11, 28, 17, 45, tzinfo=timezone.utc)
    assert data_refresh.next_run(datetime(2026, 11, 28, 18, 0, tzinfo=timezone.utc)) == \
        datetime(2026, 11, 29, 17, 45, tzinfo=timezone.utc)


def test_off_in_tests_and_by_default(monkeypatch):
    monkeypatch.setenv("CRIMERADAR_AUTO_REFRESH", "1")
    assert not data_refresh.enabled()          # offline wins
    monkeypatch.delenv("CRIMERADAR_OFFLINE")
    assert data_refresh.enabled()
    monkeypatch.delenv("CRIMERADAR_AUTO_REFRESH")
    assert not data_refresh.enabled()


def test_refresh_runs_the_pipeline_steps_in_order(exports_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("CRIMERADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CRIMERADAR_APP_EXPORTS", str(exports_dir))
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        assert kw["env"]["CRIMERADAR_DATA_DIR"] == str(tmp_path) and kw["timeout"] > 0
        return subprocess.CompletedProcess(cmd, 0, "Plan: window (the city published new data)\n", "")

    out = data_refresh.refresh_now(runner)
    assert [c[2] if c[1] == "-m" else c[1] for c in calls] == ["pipeline", "build", "pipeline"]
    assert calls[0][-1] == "ingest" and calls[-1][-1] == "export"
    assert out["ingest"] == "window (the city published new data)"
    assert out["lastError"] is None and out["lastSuccess"] and out["dataAsOf"].startswith("2026-11-28T07:00")  # 11 pm Seattle time = 07:00 UTC
    assert (tmp_path / "backend" / "refresh_status.json").exists()


def test_a_failed_step_keeps_the_old_data(tmp_path, monkeypatch):
    monkeypatch.setenv("CRIMERADAR_DATA_DIR", str(tmp_path))

    def runner(cmd, **kw):
        failing = "build" in cmd
        return subprocess.CompletedProcess(cmd, 1 if failing else 0, "", "Failure in test not_null_offense_id")

    out = data_refresh.refresh_now(runner)
    assert "transform failed" in out["lastError"] and "not_null_offense_id" in out["lastError"]
    assert out["running"] is False


def test_status_endpoint(exports_dir, monkeypatch):
    monkeypatch.setenv("CRIMERADAR_APP_EXPORTS", str(exports_dir))
    body = TestClient(app).get("/api/data/status").json()
    assert body["enabled"] is False and body["schedule"] == "off"
    assert body["dataAsOf"].startswith("2026-11-28T07:00") and "tazs-3rd5" in body["source"]
