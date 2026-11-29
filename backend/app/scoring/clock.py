"""Departure times in Seattle local time."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .. import config

SEATTLE = ZoneInfo(config.TIMEZONE)


def now() -> datetime:
    return datetime.now(SEATTLE).replace(second=0, microsecond=0)


def parse_departure(value: str | None) -> datetime:
    """ISO date-time (a value without an offset is Seattle time), or None for now. Returned naive, local."""
    if not value or value == "now":
        return now().replace(tzinfo=None)
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("leaveAt must be an ISO date-time like 2026-11-28T21:30, or 'now'") from None
    if when.tzinfo is not None:
        when = when.astimezone(SEATTLE)
    return when.replace(tzinfo=None, second=0, microsecond=0)


def clock_label(when: datetime) -> str:
    return when.strftime("%-I:%M %p").lower().replace(":00", "")
