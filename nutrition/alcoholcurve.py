"""The night after a drink: overnight HRV and resting heart rate against the
glasses of the evening before, from his own nights. Pure.

A night belongs to the evening it follows: the watch files a night under the
day he wakes up (``garmin_hrv.day``; that day's ``garmin_days.resting_hr`` is
mostly that night's too), so the glasses logged on day D go with the watch's
record of D + 1. Only evenings of a fully logged day count: a day without a
log is unknown, not sober.

This is a link in his own data, not proof: drinking nights are also often
late nights and weekends. The interval says whether the link is more than
noise; it cannot say what caused it.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta

from .body import t95
from .experiments import MIN_DAYS, welch

SOBER_BELOW = 0.5          # glasses: a trace (a sauce, a kombucha) is no drink
# (label, from, below) in glasses
GROUPS = [("None", 0.0, SOBER_BELOW), ("1–2", SOBER_BELOW, 2.5),
          ("3–4", 2.5, 4.5), ("5+", 4.5, math.inf)]
MEASURES = [("hrv", "Overnight HRV", "ms"),
            ("resting_hr", "Resting heart rate", "bpm")]


@dataclass
class Group:
    label: str
    nights: int
    mean: float | None


@dataclass
class Curve:
    key: str
    label: str
    unit: str
    nights: int = 0                    # nights with glasses and this measure
    drinking: int = 0                  # of those, after a drink
    groups: list[Group] = field(default_factory=list)
    after_drinking: tuple[float, float, float] | None = None   # vs sober nights
    per_glass: tuple[float, float, float] | None = None        # slope

    @property
    def enough(self) -> bool:
        return self.after_drinking is not None


def real(interval: tuple[float, float, float] | None) -> bool:
    """Whether a difference with its 95% interval is more than noise."""
    return interval is not None and (interval[1] > 0 or interval[2] < 0)


def pairs(glasses_by_day: dict[str, float], watch: list[dict],
          key: str) -> list[tuple[float, float]]:
    """(glasses that evening, the night's value) for every night whose
    evening was logged and whose value the watch has."""
    out = []
    for row in watch:
        value = row.get(key)
        if value is None:
            continue
        evening = (date.fromisoformat(row["day"]) - timedelta(days=1)).isoformat()
        if evening in glasses_by_day:
            out.append((glasses_by_day[evening], float(value)))
    return out


def slope(points: list[tuple[float, float]]) -> tuple[float, float, float] | None:
    """The change per glass (least squares) with its 95% interval, or None
    when there are too few nights or every night had the same glasses."""
    n = len(points)
    if n < 2 * MIN_DAYS:
        return None
    mx = statistics.fmean(x for x, _ in points)
    my = statistics.fmean(y for _, y in points)
    sxx = sum((x - mx) ** 2 for x, _ in points)
    if sxx == 0:
        return None
    b = sum((x - mx) * (y - my) for x, y in points) / sxx
    sse = sum((y - my - b * (x - mx)) ** 2 for x, y in points)
    margin = t95(n - 2) * math.sqrt(sse / (n - 2) / sxx)
    return b, b - margin, b + margin


def curve(points: list[tuple[float, float]], key: str, label: str, unit: str) -> Curve:
    sober = [y for x, y in points if x < SOBER_BELOW]
    drank = [y for x, y in points if x >= SOBER_BELOW]
    result = Curve(key, label, unit, nights=len(points), drinking=len(drank))
    for name, low, high in GROUPS:
        values = [y for x, y in points if low <= x < high]
        result.groups.append(
            Group(name, len(values), statistics.fmean(values) if values else None))
    result.after_drinking = welch(sober, drank)
    if result.after_drinking is not None:
        result.per_glass = slope(points)
    return result


def curves(glasses_by_day: dict[str, float], watch: list[dict]) -> list[Curve]:
    """One curve per measure the watch has any night of."""
    out = []
    for key, label, unit in MEASURES:
        points = pairs(glasses_by_day, watch, key)
        if points:
            out.append(curve(points, key, label, unit))
    return out


def _nights(n: int) -> str:
    return f"{n} night" + ("" if n == 1 else "s")


def _interval(i: tuple[float, float, float]) -> str:
    return f"{i[1]:+.1f} to {i[2]:+.1f}"


def verdict(c: Curve) -> str:
    """What the nights say about one measure, in a sentence or two. A
    difference is only called one when its interval leaves zero out."""
    if not c.enough:
        return (f"Too early to tell: {_nights(c.drinking)} after a drink and "
                f"{_nights(c.nights - c.drinking)} after none so far, and it takes "
                f"at least {MIN_DAYS} of each.")
    diff = c.after_drinking
    if not real(diff):
        return (f"Too small to tell: after a drink it was {diff[0]:+.1f} {c.unit} "
                f"on average, but the 95% interval ({_interval(diff)}) includes no "
                f"difference. {_nights(c.nights)} so far.")
    text = (f"After a drink it was {abs(diff[0]):.1f} {c.unit} "
            f"{'lower' if diff[0] < 0 else 'higher'} on average than after none "
            f"(95% interval {_interval(diff)}).")
    if c.per_glass is not None:
        text += (f" Per glass: {c.per_glass[0]:+.1f} {c.unit} ({_interval(c.per_glass)})"
                 if real(c.per_glass) else " Per glass: too small to tell yet")
        text += "."
    return text
