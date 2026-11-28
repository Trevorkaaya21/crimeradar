"""Keep a local copy of recent Seattle crime data up to date.

The city replaces its whole dataset about once a day, so there is no way to ask the API for
"rows changed since yesterday". Instead:

- The first run (and one run every 7 days) downloads everything since Jan 1, two years ago.
- Every other run re-downloads a rolling window: rows whose offense OR report date falls in
  the last 90 days. That catches late reports (12% arrive more than a week after the offense)
  and corrections. Rows in the window that vanished upstream are dropped too.
- A run is skipped when the city has not published anything new since the last one.

Bronze keeps the source's text values untouched; dbt casts and cleans them (see transform/).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from . import config
from .socrata import SocrataClient

FULL, WINDOW, SKIP = "full", "window", "skip"


@dataclass(frozen=True)
class Plan:
    mode: str
    history_start: date
    window_start: date
    reason: str


def seattle_today() -> date:
    return datetime.now(ZoneInfo(config.TIMEZONE)).date()


def history_start(today: date, years_back: int) -> date:
    return date(today.year - years_back, 1, 1)


def window_start(today: date, days: int) -> date:
    return today - timedelta(days=days)


def soql_timestamp(day: date) -> str:
    return f"{day.isoformat()}T00:00:00"


def full_where(start: date) -> str:
    return f"offense_date >= '{soql_timestamp(start)}'"


def window_where(start: date, window_from: date) -> str:
    w = soql_timestamp(window_from)
    return f"{full_where(start)} AND (offense_date >= '{w}' OR report_date_time >= '{w}')"


def in_window(frame: pd.DataFrame, window_from: date) -> pd.Series:
    """Rows the window query would return. ISO timestamps compare correctly as text."""
    w = soql_timestamp(window_from)
    offense = (frame["offense_date"] >= w).fillna(False)
    reported = (frame["report_date_time"] >= w).fillna(False)
    return (offense | reported).astype(bool)


def to_frame(rows: list[dict], ingested_at: str) -> pd.DataFrame:
    frame = pd.DataFrame.from_records(rows, columns=list(config.COLUMNS)).astype("string")
    frame["_ingested_at"] = pd.Series([ingested_at] * len(frame), dtype="string")
    return frame


def merge_window(existing: pd.DataFrame, fresh: pd.DataFrame, start: date, window_from: date) -> pd.DataFrame:
    """Replace the rolling window in `existing` with `fresh`, and drop rows older than `start`."""
    old_enough = (existing["offense_date"] >= soql_timestamp(start)).fillna(False).astype(bool)
    keep = existing[old_enough & ~in_window(existing, window_from)]
    keep = keep[~keep["offense_id"].isin(fresh["offense_id"])]
    merged = pd.concat([keep, fresh], ignore_index=True)
    return merged.sort_values("offense_id", kind="stable").reset_index(drop=True)


def load_state(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def choose_plan(state: dict, bronze_exists: bool, source_updated_at: int, today: date,
                years_back: int, window_days: int, force_full: bool = False) -> Plan:
    start = history_start(today, years_back)
    window_from = window_start(today, window_days)

    def plan(mode: str, reason: str) -> Plan:
        return Plan(mode, start, window_from, reason)

    if force_full:
        return plan(FULL, "full refresh requested")
    if not bronze_exists or not state:
        return plan(FULL, "no local data yet")
    if state.get("years_back") != years_back:
        return plan(FULL, "history length changed")
    last_full = date.fromisoformat(state.get("last_full_refresh", "1970-01-01"))
    if (today - last_full).days >= config.FULL_REFRESH_EVERY_DAYS:
        return plan(FULL, f"last full refresh was {(today - last_full).days} days ago")
    if state.get("source_updated_at") == source_updated_at:
        return plan(SKIP, "the city has not published new data since the last sync")
    return plan(WINDOW, f"re-downloading the last {window_days} days")


def write_parquet(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    frame.to_parquet(tmp, index=False)
    tmp.replace(path)


def run(force_full: bool = False, client: SocrataClient | None = None, today: date | None = None,
        log=print) -> dict:
    client = client or SocrataClient(app_token=config.app_token())
    today = today or seattle_today()
    bronze, state_file = config.bronze_path(), config.state_path()
    state = load_state(state_file)
    years, days = config.years_back(), config.window_days()

    source_updated_at = client.dataset_updated_at()
    plan = choose_plan(state, bronze.exists(), source_updated_at, today, years, days, force_full)
    log(f"Plan: {plan.mode} ({plan.reason})")
    if plan.mode == SKIP:
        return {"mode": SKIP, "rows": state.get("rows"), "reason": plan.reason}

    where = full_where(plan.history_start) if plan.mode == FULL else window_where(plan.history_start, plan.window_start)
    ingested_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows: list[dict] = []
    for page in client.fetch(where, config.COLUMNS):
        rows.extend(page)
        log(f"  downloaded {len(rows):,} rows")
    fresh = to_frame(rows, ingested_at)

    if plan.mode == FULL:
        result = fresh.sort_values("offense_id", kind="stable").reset_index(drop=True)
    else:
        result = merge_window(pd.read_parquet(bronze), fresh, plan.history_start, plan.window_start)

    # The source itself repeats a few offense_ids (one offense tagged with two shooting types);
    # bronze keeps them and dbt's staging model picks one. Exact copies are dropped here.
    result = result.drop_duplicates(subset=list(config.COLUMNS)).reset_index(drop=True)
    repeated = int(result["offense_id"].duplicated().sum())
    if repeated:
        log(f"  note: {repeated} offense_id values appear more than once in the source; dbt keeps one of each")
    write_parquet(result, bronze)

    new_state = {
        "last_run": ingested_at,
        "last_mode": plan.mode,
        "last_full_refresh": today.isoformat() if plan.mode == FULL else state.get("last_full_refresh"),
        "source_updated_at": source_updated_at,
        "years_back": years,
        "window_days": days,
        "history_start": plan.history_start.isoformat(),
        "rows": int(len(result)),
        "rows_downloaded": int(len(fresh)),
    }
    state_file.write_text(json.dumps(new_state, indent=2) + "\n")
    log(f"Saved {len(result):,} rows to {bronze}")
    return {"mode": plan.mode, **new_state}
