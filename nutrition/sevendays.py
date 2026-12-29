"""The last seven days against his own normal: the 30 days before. Pure.

A number per day (hours slept, steps, calories eaten) is averaged over the
week and over the 30 days before it, over the days that have one. The week is
called higher or lower than usual only when its average lies outside what an
average of that many ordinary days would usually be: the normal's mean plus or
minus two standard errors. Days close together are alike, so read it as a
pointer to look, not as a test.

Nothing is said about the normal before it has ``MIN_NORMAL`` days, and no
verdict is given on a week with fewer than ``MIN_WEEK``.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import date, timedelta

from . import activities

WEEK = 7
NORMAL_DAYS = 30
MIN_WEEK = 4          # days of the week with a number, for a verdict
MIN_NORMAL = 14       # days of the 30 before with a number, for a normal


def days_back(last: date, count: int) -> list[str]:
    """``count`` days ending on ``last``, oldest first, as ISO dates."""
    return [(last - timedelta(days=n)).isoformat() for n in range(count - 1, -1, -1)]


def periods(last: date) -> tuple[list[str], list[str]]:
    """The week ending on ``last`` and the 30 days before that week."""
    week = days_back(last, WEEK)
    return week, days_back(last - timedelta(days=WEEK), NORMAL_DAYS)


@dataclass
class Compared:
    value: float | None = None       # the week's average; None without a single day
    days: int = 0                    # days of the week that have a number
    normal: float | None = None      # the average of the 30 days before; None when too few
    normal_days: int = 0
    verdict: str = ""                # "higher", "lower", "usual" or "" (not said)

    @property
    def days_to_go(self) -> int:
        """How many more days the normal needs before it is shown."""
        return max(0, MIN_NORMAL - self.normal_days)


def compare(by_day: dict[str, float | None], week: list[str],
            normal: list[str]) -> Compared:
    """``by_day``: a number per ISO day; a day without one, or with None, is
    left out of both averages."""
    now = [by_day[d] for d in week if by_day.get(d) is not None]
    before = [by_day[d] for d in normal if by_day.get(d) is not None]
    out = Compared(days=len(now), normal_days=len(before))
    if now:
        out.value = statistics.fmean(now)
    if len(before) >= MIN_NORMAL:
        out.normal = statistics.fmean(before)
        if len(now) >= MIN_WEEK:
            margin = 2 * statistics.stdev(before) / math.sqrt(len(now))
            difference = out.value - out.normal
            out.verdict = ("usual" if abs(difference) <= margin
                           else "higher" if difference > 0 else "lower")
    return out


def per_sport(workouts: list[dict], week: list[str]) -> list[dict]:
    """The week's training per kind of workout: ``[{type_key, name, sessions,
    seconds, kcal}]``, the most time first. ``workouts``: whole workouts (a
    part of one is inside it and not counted again)."""
    days = set(week)
    found: dict[str, dict] = {}
    for workout in workouts:
        if workout["day"] not in days:
            continue
        kind = workout.get("type_key")
        if activities.sport_of(workout) == activities.REPCOUNTER:
            kind = activities.REPCOUNTER              # Garmin's type for it is "other"
        key = kind or workout.get("name") or ""
        row = found.setdefault(key, {"type_key": kind,
                                     "name": workout.get("name"),
                                     "sessions": 0, "seconds": 0.0, "kcal": 0.0})
        row["sessions"] += 1
        row["seconds"] += workout.get("duration_s") or 0.0
        row["kcal"] += workout.get("kcal") or 0.0
    return sorted(found.values(), key=lambda r: (-r["seconds"], r["type_key"] or ""))


def counted(workouts: list[dict], since: str) -> list[dict]:
    """The workouts from ``since`` on ("" for all): ``garmin_sync.count_from``."""
    return [w for w in workouts if w["day"] >= since]


def training_seconds(workouts: list[dict], watch_days: list[str]) -> dict[str, float]:
    """Seconds trained per day the watch has a record of: 0 on a day without
    a workout, so a rest day counts as one."""
    out = {day: 0.0 for day in watch_days}
    for workout in workouts:
        if workout["day"] in out:
            out[workout["day"]] += workout.get("duration_s") or 0.0
    return out
