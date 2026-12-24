"""What "today" is.

A day can end after midnight: with the "day ends at" setting on 04:00, a
snack at 00:30 still belongs to the day before, and a page left open past
midnight keeps logging to it until 04:00. Every "today" in the app comes
from here (``today``, ``today_iso``), never from ``date.today()``.

The setting is applied by the page wrapper in ``main.py`` on every page
(``set_day_end``), like the grade formula; it is one value for the whole
process, which is fine for one user. Pure: no database, no UI.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

# The choices in Settings, "HH:00"; 00:00 is a day that ends at midnight.
DAY_ENDS = ("00:00", "01:00", "02:00", "03:00", "04:00", "05:00", "06:00")

_day_end_hours = 0


def set_day_end(value: str | None) -> None:
    """Apply the "day ends at" setting ("04:00"). Anything unknown: midnight."""
    global _day_end_hours
    _day_end_hours = int(value[:2]) if value in DAY_ENDS else 0


def day_end_hours() -> int:
    return _day_end_hours


def _now() -> datetime:
    """The local date and time (online the container runs on
    Europe/Amsterdam, see the Dockerfile). Tests replace this."""
    return datetime.now()


def now() -> datetime:
    """The local date and time on the clock, whatever the "day ends at"
    setting says: for what happened at a moment (a workout's start)."""
    return _now()


def today() -> date:
    """The date of the day it is now: before the day's end (say 04:00),
    still yesterday's date."""
    return (_now() - timedelta(hours=_day_end_hours)).date()


def today_iso() -> str:
    return today().isoformat()


def calendar_today() -> date:
    """The date on the calendar, whatever the "day ends at" setting says: the
    watch's days end at midnight (garmin_sync)."""
    return _now().date()


def day_hours(hhmm: str) -> float:
    """A clock time ("HH:MM") as hours since the start of its day: a time
    after midnight but before the day's end counts on from 24 ("00:30" is
    24.5 when the day ends at 04:00), so it sorts after the evening."""
    hour, minute = hhmm.split(":")[:2]
    hours = int(hour) + int(minute) / 60
    return hours + 24 if hours < _day_end_hours else hours
