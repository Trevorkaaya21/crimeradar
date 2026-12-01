"""Daily crime-data refresh inside the API process, so the hosted app always scores the newest data.

It runs the data team's own pipeline, unchanged, in the repo root:

    python -m pipeline ingest      only the last 90 days (or everything once a week); skipped when the
                                   city has published nothing new (SPD's open-data API, data.seattle.gov)
    dbt build                      bronze -> silver -> gold, with the 30 data tests
    python -m pipeline export      data/exports/app/*.parquet

The risk model notices the new files and rebuilds itself on the next request (riskmodel.get_model),
so routes, parking, the assistant and the heatmap all move to the new data without a restart. If any
step fails, the old files stay in place and the app keeps serving them; the status says why.

The city republishes the whole dataset once a day (around 16:00 UTC), so once a day is as fresh as
SPD crime data gets: there is no live feed of individual crime reports. Real-time incidents come from
Seattle Fire 911 dispatches, which the alerts refresher already reads every few minutes.

Settings:
    CRIMERADAR_AUTO_REFRESH=1        turn it on (the Hugging Face image does; off locally and in tests)
    CRIMERADAR_REFRESH_AT=17:45      daily run time, UTC (after the city's update, like the data workflow)
    CRIMERADAR_REFRESH_STALE_HOURS=26  also run soon after start-up when the data is older than this

Run once by hand: PYTHONPATH=backend .venv/bin/python -m app.data_refresh
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
from zoneinfo import ZoneInfo
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

from . import config

log = logging.getLogger(__name__)
STATUS_FILE = "refresh_status.json"
STEP_TIMEOUT_S = 20 * 60
START_DELAY_S = 60          # let the server answer requests first
_lock = Lock()
_status: dict = {}


def enabled() -> bool:
    return os.environ.get("CRIMERADAR_AUTO_REFRESH", "") in ("1", "true", "yes") and not config.offline()


def run_at() -> tuple[int, int]:
    """When the daily refresh runs (CRIMERADAR_REFRESH_AT, "HH:MM"). A value that is not a time ("5pm") falls back to
    17:45 instead of stopping the refresh task."""
    hh, _, mm = os.environ.get("CRIMERADAR_REFRESH_AT", "17:45").partition(":")
    try:
        return int(hh) % 24, int(mm or 0) % 60
    except ValueError:
        log.warning("CRIMERADAR_REFRESH_AT=%r is not HH:MM; using 17:45", os.environ.get("CRIMERADAR_REFRESH_AT"))
        return 17, 45


def next_run(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    hour, minute = run_at()
    at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return at if at > now else at + timedelta(days=1)


def data_as_of() -> datetime | None:
    """When the city published the data we serve (from the pipeline's analysis_window export)."""
    path = config.app_exports() / "analysis_window.parquet"
    if not path.exists():
        return None
    import duckdb
    value = duckdb.connect().execute(f"select data_as_of from read_parquet('{path}')").fetchone()[0]
    # The city's report times are Seattle local time with no zone: label them so (they were stamped UTC, 8 hours early,
    # which also made the data look older than it is to is_stale()).
    if value and value.tzinfo is None:
        return value.replace(tzinfo=ZoneInfo(config.TIMEZONE)).astimezone(timezone.utc)
    return value


def is_stale(now: datetime | None = None) -> bool:
    as_of = data_as_of()
    hours = float(os.environ.get("CRIMERADAR_REFRESH_STALE_HOURS", "26"))
    return as_of is None or (now or datetime.now(timezone.utc)) - as_of > timedelta(hours=hours)


def _dbt() -> list[str]:
    exe = Path(sys.executable).with_name("dbt")
    return [str(exe) if exe.exists() else "dbt"]


def steps() -> list[tuple[str, list[str]]]:
    return [
        ("ingest", [sys.executable, "-m", "pipeline", "ingest"]),
        ("transform", [*_dbt(), "build", "--project-dir", "transform", "--profiles-dir", "transform", "--quiet"]),
        ("export", [sys.executable, "-m", "pipeline", "export"]),
    ]


def _save() -> None:
    try:
        path = config.backend_data() / STATUS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(_status, indent=1, default=str))
    except OSError:
        pass


def _load() -> None:
    try:
        _status.update(json.loads((config.backend_data() / STATUS_FILE).read_text()))
    except (OSError, ValueError):
        pass


def _ingest_plan(output: str) -> str | None:
    """The ingest step's own words, e.g. "skip (the city has not published new data since the last sync)"."""
    for line in output.splitlines():
        if line.startswith("Plan: "):
            return line[len("Plan: "):].strip()
    return None


def refresh_now(runner=subprocess.run) -> dict:
    """Run the pipeline once. Returns the status; never raises."""
    if not _lock.acquire(blocking=False):
        return {**_status, "message": "a refresh is already running"}
    started = time.monotonic()
    try:
        _status.update(running=True, lastRun=datetime.now(timezone.utc).isoformat(timespec="seconds"), lastError=None)
        env = {**os.environ, "CRIMERADAR_DATA_DIR": str(config.data_dir())}
        (config.data_dir() / "warehouse").mkdir(parents=True, exist_ok=True)
        plan = None
        for name, cmd in steps():
            log.info("data refresh: %s", name)
            try:
                done = runner(cmd, cwd=config.REPO, env=env, capture_output=True, text=True, timeout=STEP_TIMEOUT_S)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RuntimeError(f"{name} could not run: {type(exc).__name__}") from exc
            if done.returncode != 0:
                tail = (done.stderr or done.stdout or "").strip().splitlines()[-3:]
                raise RuntimeError(f"{name} failed (exit {done.returncode}): {' | '.join(tail)[:500]}")
            if name == "ingest":
                plan = _ingest_plan(done.stdout or "")
        as_of = data_as_of()
        _status.update(lastSuccess=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       dataAsOf=as_of.isoformat() if as_of else None, ingest=plan)
        try:  # warm the rebuilt model now rather than on a visitor's request
            from .scoring.riskmodel import get_model
            _status["model"] = {"history": get_model().meta()["history"]}
        except Exception as exc:  # noqa: BLE001 - the data is refreshed even if the warm-up fails
            log.warning("model warm-up after refresh failed: %s", exc)
    except Exception as exc:  # noqa: BLE001 - keep serving the old data
        _status["lastError"] = str(exc)
        log.warning("data refresh failed; keeping the previous data: %s", exc)
    finally:
        _status.update(running=False, durationS=round(time.monotonic() - started, 1))
        _save()
        _lock.release()
    return dict(_status)


def status() -> dict:
    as_of = data_as_of()
    out = {k: v for k, v in _status.items() if k != "running"}
    from . import data_download
    if data_download.release_url():
        out["download"] = data_download.last()
    out.update(enabled=enabled(), running=_lock.locked(), dataAsOf=as_of.isoformat() if as_of else None,
               nextRun=next_run().isoformat(timespec="minutes") if enabled() else None,
               schedule=f"daily at {run_at()[0]:02d}:{run_at()[1]:02d} UTC" if enabled() else "off",
               source="Seattle Police Department, SPD Crime Data (data.seattle.gov/d/tazs-3rd5)")
    return out


async def _loop() -> None:
    await asyncio.sleep(START_DELAY_S)
    if is_stale():
        await asyncio.to_thread(refresh_now)
    while True:
        wait = (next_run() - datetime.now(timezone.utc)).total_seconds()
        await asyncio.sleep(max(wait, 1))
        await asyncio.to_thread(refresh_now)


def start() -> asyncio.Task | None:
    _load()
    if not enabled():
        return None
    return asyncio.get_event_loop().create_task(_loop(), name="data-refresh")


async def stop(task: asyncio.Task | None) -> None:
    if task:
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(refresh_now(), indent=1, default=str))
