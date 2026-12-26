"""The stamina bar on Home: Garmin's Body Battery, put into rows that add up.
Pure.

Garmin gives a day's level as of the last sync (``bb_latest``; for a day gone
by, where it ended), its highest and lowest, how much was charged and drained
since midnight, and events: a night's sleep, an activity, each with what it
did to the level. So the day began at latest - charged + drained, and what the
events do not explain is the rest of the day.

Nothing here is the app's own estimate. A number Garmin did not give is None,
never 0.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

FULL = 100                  # Garmin's own scale; the Venu 4 once gave a 102
DAYS = 7
SAME_START_MINUTES = 5      # an event and a workout that start this close are one


@dataclass
class Part:
    label: str
    points: int             # what it did to the level; + charged, - drained
    seconds: float | None = None


def level(value: int | None) -> int | None:
    return None if value is None else max(0, min(FULL, value))


def events(row: dict) -> list[dict]:
    """The events of a day (``garmin.battery_details``), as stored."""
    try:
        found = json.loads(row.get("bb_events") or "[]")
    except ValueError:
        return []
    return found if isinstance(found, list) else []


def _minutes_apart(a: str, b: str) -> float:
    try:
        return abs((datetime.fromisoformat(a) - datetime.fromisoformat(b)
                    ).total_seconds()) / 60
    except (TypeError, ValueError):
        return float("inf")


def _label(event: dict, workouts: list[dict], name: Callable[[dict], str]) -> str:
    kind = event.get("type") or ""
    if kind == "ACTIVITY":
        for workout in workouts:
            if _minutes_apart(event.get("start"), workout.get("start_local")
                              ) <= SAME_START_MINUTES:
                return name(workout)
    return kind.replace("_", " ").capitalize() or "Something else"


def start_level(row: dict) -> int | None:
    """The level at the start of the day, None when Garmin left out a number
    it is worked out from."""
    latest, up, down = (row.get(k) for k in ("bb_latest", "bb_charged", "bb_drained"))
    return None if None in (latest, up, down) else latest - up + down


def parts(row: dict, workouts: list[dict], name: Callable[[dict], str]) -> list[Part]:
    """What each event did, in the order Garmin gives them, and the rest of
    the day: together with ``start_level`` they add up to the latest level.
    Without a start level only the events, for then the rest is not known."""
    out = [Part(_label(e, workouts, name), e["impact"], e.get("seconds"))
           for e in events(row) if e.get("impact") is not None]
    start = start_level(row)
    if start is not None:
        rest = row["bb_latest"] - start - sum(p.points for p in out)
        if rest or not out:
            out.append(Part("Rest of the day", rest))
    return out


def week(rows: list[dict], today: date) -> list[tuple[date, int | None, int | None]]:
    """(day, highest, latest) for the seven days up to ``today``."""
    by_day = {r["day"]: r for r in rows}
    days = [today - timedelta(days=n) for n in range(DAYS - 1, -1, -1)]
    return [(d, level(by_day.get(d.isoformat(), {}).get("bb_max")),
             level(by_day.get(d.isoformat(), {}).get("bb_latest"))) for d in days]
