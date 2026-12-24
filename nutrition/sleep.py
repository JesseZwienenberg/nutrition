"""The Sleep page's sums: how long and how well he slept, when he went to
sleep and woke up and how regular that is, and the night's HRV and resting
heart rate over time. Pure: no database, no UI.

``nights`` everywhere: ``db.nights()``, a night filed under the day he woke
up, oldest first; any number of a night can be None and is then left out of
that average, never taken for 0.

Clock times are averaged on a clock that starts at noon (``since_noon``), so
23:30 and 00:30 average to midnight and not to noon.
"""
from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta

MIN_FOR_SPREAD = 5            # nights before "how regular" is said
AVERAGE_OVER = 7              # nights in the moving average on the charts
STAGES = [("deep_s", "Deep"), ("light_s", "Light"), ("rem_s", "REM"),
          ("awake_s", "Awake")]
# What the page can draw over time: (key of a night, label, unit).
MEASURES = [("score", "Sleep score", ""), ("hrv", "Overnight HRV", "ms"),
            ("resting_hr", "Resting heart rate", "bpm")]


def in_range(nights: list[dict], start: str) -> list[dict]:
    """The nights that ended on ``start`` or later ("" for all)."""
    return [n for n in nights if n["day"] >= start]


def _moment(text: str | None) -> datetime | None:
    try:
        return datetime.strptime((text or "")[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def since_noon(text: str | None) -> float | None:
    """A moment's clock time as hours since noon: 23:30 is 11.5, 00:30 is
    12.5, 07:00 is 19. None when there is no moment."""
    moment = _moment(text)
    if moment is None:
        return None
    return (moment.hour + moment.minute / 60 + moment.second / 3600 - 12) % 24


def clock_time(hours_since_noon: float) -> str:
    """11.5 -> "23:30"."""
    total = int(round((hours_since_noon + 12) * 60)) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def _values(nights: list[dict], key: str) -> list[float]:
    return [float(n[key]) for n in nights if n.get(key) is not None]


def _mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def summary(nights: list[dict]) -> dict:
    """The nights as numbers. ``nights``: how many have a sleep time;
    ``avg_sleep_s``; ``avg_score``; ``avg_hrv``; ``avg_resting_hr``;
    ``asleep`` and ``awake``: the average clock time he fell asleep and woke
    up, as hours since noon; ``asleep_spread_min`` and ``awake_spread_min``:
    the standard deviation of those times in minutes (None under
    ``MIN_FOR_SPREAD`` nights: a spread of three nights says nothing);
    ``shortest`` and ``longest``: the nights themselves. None for what no
    night has."""
    slept = [n for n in nights if n.get("sleep_s")]
    asleep = [h for h in (since_noon(n.get("start_local")) for n in nights)
              if h is not None]
    awake = [h for h in (since_noon(n.get("end_local")) for n in nights)
             if h is not None]

    def spread(hours: list[float]) -> float | None:
        return statistics.stdev(hours) * 60 if len(hours) >= MIN_FOR_SPREAD else None

    return {
        "nights": len(slept),
        "avg_sleep_s": _mean([n["sleep_s"] for n in slept]),
        "avg_score": _mean(_values(nights, "score")),
        "avg_hrv": _mean(_values(nights, "hrv")),
        "avg_resting_hr": _mean(_values(nights, "resting_hr")),
        "asleep": _mean(asleep), "awake": _mean(awake),
        "asleep_spread_min": spread(asleep), "awake_spread_min": spread(awake),
        "shortest": min(slept, key=lambda n: n["sleep_s"]) if slept else None,
        "longest": max(slept, key=lambda n: n["sleep_s"]) if slept else None,
    }


def stage_shares(nights: list[dict]) -> list[tuple[str, float, float]]:
    """(label, average seconds, share of the time in bed the stages add up
    to) per stage, over the nights that have every stage; [] without one."""
    whole = [n for n in nights if all(n.get(k) is not None for k, _ in STAGES)]
    if not whole:
        return []
    means = [(label, statistics.fmean(n[key] for n in whole)) for key, label in STAGES]
    total = sum(m for _, m in means)
    return [(label, m, m / total if total else 0.0) for label, m in means]


def moving_average(points: list[tuple[str, float]],
                   over: int = AVERAGE_OVER) -> list[tuple[str, float]]:
    """Per point the mean of the values of the ``over`` days up to and
    including its day (by the calendar, so a night the watch missed is a gap
    and not a neighbour); only where at least half of them have a value."""
    out = []
    for day, _ in points:
        first = (date.fromisoformat(day) - timedelta(days=over - 1)).isoformat()
        window = [v for d, v in points if first <= d <= day]
        if len(window) * 2 >= over:
            out.append((day, statistics.fmean(window)))
    return out


def series(nights: list[dict], key: str) -> list[tuple[str, float]]:
    """(day, value) for the nights that have the number, oldest first."""
    return [(n["day"], float(n[key])) for n in nights if n.get(key) is not None]


def windows(nights: list[dict]) -> list[tuple[str, float, float]]:
    """(day, fell asleep, woke up) in hours since noon for the nights that
    have both moments; a wake time before the sleep time (a clock that
    jumped) is left out."""
    out = []
    for night in nights:
        start, end = since_noon(night.get("start_local")), since_noon(night.get("end_local"))
        if start is not None and end is not None and end > start:
            out.append((night["day"], start, end))
    return out


def regular(spread_min: float | None) -> str:
    """ "within about 40 minutes" for a spread, "" when it is not known. Two
    in three nights lie within one standard deviation of the average."""
    if spread_min is None:
        return ""
    minutes = max(5, int(round(spread_min / 5)) * 5)
    text = f"{minutes} minutes" if minutes < 90 else f"{minutes / 60:.1f} hours"
    return f"within about {text} on two nights in three"
