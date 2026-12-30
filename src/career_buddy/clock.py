"""Time helpers. Everything stored is naive UTC; everything shown is Asia/Kolkata."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from career_buddy import config


def utcnow() -> datetime:
    """Current time as a naive UTC datetime, to the second (the form stored in Parquet)."""
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def today_utc() -> date:
    """Date used for stored data such as snapshots."""
    return utcnow().date()


def display_tz() -> ZoneInfo:
    return ZoneInfo(config.settings()["display_timezone"])


def today_local() -> date:
    """Date used in report file names and headings (India)."""
    return datetime.now(display_tz()).date()


def to_utc_naive(value: datetime | str | int | float | None) -> datetime | None:
    """Convert ISO text, epoch seconds or milliseconds, or a datetime to naive UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, int | float):
        seconds = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(seconds, UTC).replace(tzinfo=None, microsecond=0)
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return value.replace(microsecond=0)


def to_local(value: datetime, zone: ZoneInfo | None = None) -> datetime:
    """`zone` saves looking up the setting again when many times are converted."""
    return value.replace(tzinfo=UTC).astimezone(zone or display_tz())


def show(value: datetime | None) -> str:
    """Format a stored UTC time for people, for example `27 Dec 2026, 06:47 IST`."""
    return to_local(value).strftime("%d %b %Y, %H:%M IST") if value else "not stated"
