"""Small, dependency-free statistics for the Trends page. Every function
treats None as "not logged" and leaves it out, rather than as zero."""
from __future__ import annotations

import math
from typing import Callable, Iterable, Sequence


def _present(values: Iterable[float | None]) -> list[float]:
    return [v for v in values if v is not None]


def mean(values: Iterable[float | None]) -> float | None:
    vals = _present(values)
    return sum(vals) / len(vals) if vals else None


def rolling_mean(values: Sequence[float | None], window: int = 7,
                 min_points: int = 3) -> list[float | None]:
    """Trailing mean over the last ``window`` positions, using only the
    logged values in it; None where fewer than ``min_points`` were logged."""
    out: list[float | None] = []
    for i in range(len(values)):
        vals = _present(values[max(0, i - window + 1):i + 1])
        out.append(sum(vals) / len(vals) if len(vals) >= min_points else None)
    return out


def period_compare(now: Iterable[float | None], prev: Iterable[float | None]
                   ) -> tuple[float | None, float | None, float | None]:
    """(average now, average before, % change) — the change is None when
    either side has no data or the earlier average is zero."""
    a, b = mean(now), mean(prev)
    pct = (a - b) / b * 100 if a is not None and b else None
    return a, b, pct


def _pairs(xs: Sequence[float | None], ys: Sequence[float | None]
           ) -> list[tuple[float, float]]:
    return [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]


def pearson(xs: Sequence[float | None], ys: Sequence[float | None]) -> float | None:
    """Pearson correlation of the positions where both are present; None
    with fewer than 3 such pairs or when either side doesn't vary."""
    pts = _pairs(xs, ys)
    if len(pts) < 3:
        return None
    mx = sum(p[0] for p in pts) / len(pts)
    my = sum(p[1] for p in pts) / len(pts)
    sxy = sum((x - mx) * (y - my) for x, y in pts)
    sxx = sum((x - mx) ** 2 for x, _ in pts)
    syy = sum((y - my) ** 2 for _, y in pts)
    if sxx == 0 or syy == 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def linear_fit(xs: Sequence[float | None], ys: Sequence[float | None]
               ) -> tuple[float, float] | None:
    """Least-squares (slope, intercept), or None if it can't be fitted."""
    pts = _pairs(xs, ys)
    if len(pts) < 2:
        return None
    mx = sum(p[0] for p in pts) / len(pts)
    my = sum(p[1] for p in pts) / len(pts)
    sxx = sum((x - mx) ** 2 for x, _ in pts)
    if sxx == 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in pts) / sxx
    return slope, my - slope * mx


def strength_label(r: float | None) -> str:
    if r is None:
        return "Not enough variation to tell"
    a = abs(r)
    if a < .2:
        return "No real link"
    if a < .4:
        return "Weak link"
    if a < .6:
        return "Moderate link"
    return "Strong link"


def band(value: float | None, goal: dict | None) -> str | None:
    """Where a value sits against a goal's five thresholds: "low_bad",
    "low", "good", "high", "high_bad" — None if there's no value or the
    goal is off. The low side collapses away when its thresholds are 0
    (stay-under nutrients like sugar)."""
    if value is None or not goal or not goal["enabled"]:
        return None
    if value > goal["unhealthy_high"]:
        return "high_bad"
    if value > goal["healthy_high"]:
        return "high"
    if value >= goal["healthy_low"]:
        return "good"
    if value >= goal["unhealthy_low"]:
        return "low"
    return "low_bad"


def in_band(value: float | None, goal: dict | None) -> bool:
    return band(value, goal) == "good"


def streaks(days: Sequence[str], ok: Callable[[str], bool | None]
            ) -> tuple[int, int]:
    """(longest, current) run of consecutive ``days`` where ``ok(day)`` is
    True. ``ok`` returning None (a day with no data) breaks a run without
    counting as a miss — the current streak is the run ending at the last
    day."""
    longest = run = 0
    for d in days:
        if ok(d):
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    return longest, run
