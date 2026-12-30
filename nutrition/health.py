"""The Health page's sums, also on Home: one line with the number that matters
now for each of the five health pages (Sleep, Activities, Body, Weight,
Alcohol). Pure.

A line shows and never judges, like the pages behind it, and what is not known
is None, never 0. "The last seven days" include today. The watch's days end at
midnight (``watch_today``), the log's when his day does (``today``).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from . import activities, body, sleep
from .nutrients import DRINKING_DAY_MIN_G, STANDARD_GLASS_G

WEEK = 7
WEIGHT_DAYS = 60            # weigh-ins the trend is worked out from
NOTHING = "Nothing from the watch yet"


@dataclass
class Line:
    key: str                # the page: theme.HEALTH has its address and icon
    value: str | None       # None: nothing known
    unit: str = ""
    short: str = ""         # what the value is, in two or three words
    detail: str = ""        # the rest, for the Health page


def _hours(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes // 60} h {minutes % 60:02d}" if minutes >= 60 else f"{minutes} min"


def _when(day: str, today: date) -> str:
    then = date.fromisoformat(day)
    ago = (today - then).days
    return ("today" if ago <= 0 else "yesterday" if ago == 1 else
            f"{ago} days ago" if ago < WEEK else f"{then.day} {then:%b}")


def _join(*bits: str) -> str:
    return " · ".join(b for b in bits if b)


def sleep_line(nights: list[dict], today: date) -> Line:
    week = sleep.summary(sleep.in_range(nights, (today - timedelta(days=WEEK - 1)).isoformat()))
    last = next((n for n in reversed(nights) if n["day"] == today.isoformat()
                 and n.get("sleep_s")), None)
    average = (f'{_hours(week["avg_sleep_s"])} on average over {week["nights"]} nights'
               if week["nights"] > 1 else "")
    if last:
        return Line("sleep", _hours(last["sleep_s"]), "", "last night", _join(
            "Last night", f'score {last["score"]:.0f}' if last.get("score") else "", average))
    if week["nights"]:
        return Line("sleep", _hours(week["avg_sleep_s"]), "", "average, 7 days",
                    f'Average of {week["nights"]} '
                    f'{"night" if week["nights"] == 1 else "nights"} in the last 7 days')
    return Line("sleep", None, detail="No night in the last 7 days" if nights else NOTHING)


def activities_line(workouts: list[dict], today: date,
                    name: Callable[[dict], str]) -> Line:
    """``workouts``: ``db.all_workouts()``; RepCounter is not
    counted. ``name``: a workout's name in words."""
    if not workouts:
        return Line("activities", None, detail=NOTHING)
    workouts = activities.counted(workouts)
    if not workouts:
        return Line("activities", None, detail="No workout yet")
    week = activities.in_range(workouts, (today - timedelta(days=WEEK - 1)).isoformat())
    seconds = sum(w["duration_s"] or 0 for w in week)
    last = workouts[-1]
    return Line("activities", str(len(week)), "workout" if len(week) == 1 else "workouts",
                "7 days", _join("Last 7 days" + (f", {_hours(seconds)}" if seconds else ""),
                                f'last: {name(last)}, {_when(last["day"], today)}'))


def body_line(nights: list[dict], today: date) -> Line:
    week = sleep.summary(sleep.in_range(nights, (today - timedelta(days=WEEK - 1)).isoformat()))
    pulse, hrv = week["avg_resting_hr"], week["avg_hrv"]
    if pulse is None:
        return Line("body", None, detail=NOTHING if not nights else
                    "No resting heart rate in the last 7 days")
    return Line("body", f"{pulse:.0f}", "bpm", "resting, 7 days", _join(
        "Resting heart rate, 7 days", f"HRV {hrv:.0f} ms" if hrv is not None else ""))


def weight_line(weights: list[dict], today: date) -> Line:
    if not weights:
        return Line("weight", None, detail="No weigh-in in the last two months")
    trend = body.trend(weights)
    now, last = trend[-1]["trend_kg"], weights[-1]["day"]
    week_ago = (date.fromisoformat(last) - timedelta(days=WEEK)).isoformat()
    earlier = [t["trend_kg"] for t in trend if t["day"] <= week_ago]
    change = ""
    if earlier:
        diff = round(now - earlier[-1], 1)
        change = f'{"+" if diff > 0 else "−" if diff < 0 else ""}{abs(diff):.1f} kg in 7 days'
    return Line("weight", f"{now:.1f}", "kg", "trend",
                _join("Trend", change, f"weighed {_when(last, today)}"))


def alcohol_line(totals: list[dict]) -> Line:
    """``totals``: his logged days of the last seven, also those not fully
    logged (a night out is often that day)."""
    if not totals:
        return Line("alcohol", None, detail="Nothing logged in the last 7 days")
    grams = [r["alcohol_g"] or 0.0 for r in totals]
    glasses = round(sum(grams) / STANDARD_GLASS_G, 1)
    days = sum(1 for g in grams if g >= DRINKING_DAY_MIN_G)
    return Line("alcohol", f"{glasses:g}", "glass" if glasses == 1 else "glasses", "7 days",
                f'Last 7 days, on {days} of {len(totals)} '
                f'logged {"day" if len(totals) == 1 else "days"}')


def lines(*, nights: list[dict], workouts: list[dict], weights: list[dict],
          totals: list[dict], today: date, watch_today: date,
          name: Callable[[dict], str]) -> list[Line]:
    return [sleep_line(nights, watch_today),
            activities_line(workouts, watch_today, name),
            body_line(nights, watch_today), weight_line(weights, today),
            alcohol_line(totals)]
