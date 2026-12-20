"""Body weight: a smoothed trend and an estimate of daily energy use.

Pure maths, no database and no UI. The idea: over a few weeks, the slope of
your weight says how far your intake was from what you burned. A kilogram of
body weight is taken as ``KCAL_PER_KG``, so

    energy use per day = average logged intake - slope (kg/day) x KCAL_PER_KG

The slope comes from a straight-line fit through the weigh-ins. Daily weight
swings a kilogram on water alone, and a swing lasts: a salty dinner is on the
scale for days. So the weigh-ins are not independent, and the fit's own
standard error is too small: in simulations its 95% interval held the true
slope only 45-85% of the time (16 December 2026). ``slope_interval`` allows
for it: see there. The interval is wide until there are a few weeks of
weigh-ins.
"""
from __future__ import annotations

import math
from datetime import date

KCAL_PER_KG = 7700.0     # the usual rule of thumb for a kilogram of body mass
MIN_WEIGH_INS = 6
MIN_SPAN_DAYS = 14
MIN_INTAKE_DAYS = 10
SMOOTHING_DAYS = 7.0     # the trend line forgets at about this pace
MIN_KG, MAX_KG = 20.0, 400.0
WINDOW_DAYS = 42         # the estimate looks at the last six weeks (Weight page, chat)

# Two-sided 95% points of Student's t, by degrees of freedom.
_T95 = {1: 12.71, 2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57, 6: 2.45, 7: 2.36, 8: 2.31,
        9: 2.26, 10: 2.23, 12: 2.18, 15: 2.13, 20: 2.09, 30: 2.04}


def t95(df: int) -> float:
    """The 95% t-value for ``df`` degrees of freedom (the next lower table
    row, so slightly wide rather than slightly narrow)."""
    if df < 1:
        return float("inf")
    return _T95[max(k for k in _T95 if k <= df)] if df < 60 else 1.96


def valid_weight(kg: float | None) -> bool:
    return kg is not None and MIN_KG <= kg <= MAX_KG


def _x(day: str, origin: str) -> int:
    return (date.fromisoformat(day) - date.fromisoformat(origin)).days


def trend(weights: list[dict]) -> list[dict]:
    """``[{day, weight_kg}]`` (sorted by day) -> ``[{day, trend_kg}]``: an
    exponential average that allows for gaps, so one heavy morning barely
    moves it and a week without weigh-ins lets the next one count more."""
    out: list[dict] = []
    level: float | None = None
    previous: str | None = None
    for w in weights:
        if level is None:
            level = w["weight_kg"]
        else:
            gap = max(1, _x(w["day"], previous))
            keep = math.exp(-gap / SMOOTHING_DAYS)
            level = keep * level + (1 - keep) * w["weight_kg"]
        previous = w["day"]
        out.append({"day": w["day"], "trend_kg": level})
    return out


def slope(weights: list[dict]) -> tuple[float, float] | None:
    """Least-squares slope in kg per day and its standard error, or None
    with fewer than three weigh-ins or all on one day."""
    if len(weights) < 3:
        return None
    origin = weights[0]["day"]
    xs = [_x(w["day"], origin) for w in weights]
    ys = [w["weight_kg"] for w in weights]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    residual = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    return b, math.sqrt(residual / (n - 2) / sxx)


# How long a swing in weight lasts, as the correlation between two weigh-ins a
# day apart. Estimated from the weigh-ins, but never taken below ``LASTS_MIN``
# (a few weeks cannot show that swings do not last) nor above ``LASTS_MAX``
# (beyond it, six weeks cannot tell a swing from the trend at all).
LASTS_MIN, LASTS_MAX = 0.5, 0.85


def _lasting(xs: list[int], residuals: list[float]) -> float:
    """The day-to-day correlation that fits the residuals best (they may lie
    days apart: a gap of g days has the correlation to the power g), from 0
    to 0.95 in steps of 0.05."""
    best, best_fit = 0.0, -math.inf
    for step in range(20):
        rho = step * 0.05
        news, spread = [residuals[0]], [1.0]
        for i in range(1, len(xs)):
            r = rho ** (xs[i] - xs[i - 1]) if rho else 0.0
            news.append(residuals[i] - r * residuals[i - 1])
            spread.append(1 - r * r)
        s2 = sum(e * e / v for e, v in zip(news, spread)) / len(news)
        if s2 <= 0:
            return 0.0
        fit = -0.5 * len(news) * math.log(s2) - 0.5 * sum(math.log(v) for v in spread)
        if fit > best_fit:
            best, best_fit = rho, fit
    return best


def slope_interval(weights: list[dict]) -> tuple[float, float] | None:
    """The slope in kg per day (the same least-squares slope as ``slope``) and
    the half-width of its 95% interval, allowing for swings that last: None
    where ``slope`` gives None.

    The scatter around the line is taken as swings that fade by a fixed share
    a day. That share is estimated from the residuals (``_lasting``), raised
    by the usual small-sample correction ((2 + 4 rho) / n: a fitted line takes
    up some of the swings, so they look shorter than they are) and kept
    between ``LASTS_MIN`` and ``LASTS_MAX``. With it: the slope's variance as
    it is under such swings, the scatter's size corrected for what the line
    took up, and Student's t at the number of weigh-ins the swings leave
    worth. Simulated (water swings of 0.6 kg lasting 0 to 0.85 a day, six
    schedules from daily for six weeks to seven weigh-ins in three): the
    interval held the true slope 94-100% of the time up to 0.7 a day and
    89-98% at 0.85, where the plain fit's held it 43-96%. The price: when the
    weigh-ins really are independent it is up to twice as wide as it need be.
    """
    fit = slope(weights)
    if fit is None:
        return None
    b = fit[0]
    origin = weights[0]["day"]
    xs = [_x(w["day"], origin) for w in weights]
    ys = [w["weight_kg"] for w in weights]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    d = [x - mx for x in xs]
    sxx = sum(v * v for v in d)
    residuals = [y - my - b * v for y, v in zip(ys, d)]
    rss = sum(e * e for e in residuals)
    if rss <= 1e-18:
        return b, 0.0
    rho = _lasting(xs, residuals)
    rho = min(LASTS_MAX, max(LASTS_MIN, rho + (2 + 4 * rho) / n))
    total = weighted = 0.0          # sums over every pair of weigh-ins
    for i in range(n):
        for j in range(n):
            r = rho ** abs(xs[i] - xs[j])
            total += r
            weighted += d[i] * r * d[j]
    # what the residuals' sum of squares is expected to be, in units of the
    # swings' variance: n less what the mean and the line took up
    left = n - total / n - weighted / sxx
    if left <= 1e-9:
        return b, math.inf
    se = math.sqrt(rss / left * weighted) / sxx
    worth = n * n / total           # weigh-ins' worth of independent ones
    return b, t95(max(1, int(worth) - 2)) * se


def energy_estimate(weights: list[dict], intake: dict[str, float]) -> dict:
    """Estimated energy use per day over the span of ``weights``.

    ``intake`` maps a day to its logged kcal (fully logged days only). The
    interval is the slope's (``slope_interval``); the logged intake is taken
    as it is. Returns
    ``{"ok": True, expenditure, low, high, intake, kg_per_week, kg_low,
    kg_high, weigh_ins, span_days, intake_days}`` or ``{"ok": False,
    "reason": ...}`` when there is too little to go on."""
    if len(weights) < MIN_WEIGH_INS:
        left = MIN_WEIGH_INS - len(weights)
        return {"ok": False, "reason":
                f"{left} more weigh-in{'s' if left != 1 else ''} needed"}
    first, last = weights[0]["day"], weights[-1]["day"]
    span = _x(last, first)
    if span < MIN_SPAN_DAYS:
        return {"ok": False, "reason":
                f"weigh-ins need to span {MIN_SPAN_DAYS} days (now {span})"}
    eaten = [kcal for day, kcal in intake.items() if first <= day <= last]
    if len(eaten) < MIN_INTAKE_DAYS:
        return {"ok": False, "reason":
                f"fewer than {MIN_INTAKE_DAYS} fully logged days in that period"}
    fit = slope_interval(weights)
    if fit is None:
        return {"ok": False, "reason": "the weigh-ins are all on one day"}
    b, margin = fit
    mean_intake = sum(eaten) / len(eaten)
    return {"ok": True,
            "expenditure": mean_intake - b * KCAL_PER_KG,
            "low": mean_intake - (b + margin) * KCAL_PER_KG,
            "high": mean_intake - (b - margin) * KCAL_PER_KG,
            "intake": mean_intake,
            "kg_per_week": b * 7, "kg_low": (b - margin) * 7,
            "kg_high": (b + margin) * 7,
            "weigh_ins": len(weights), "span_days": span,
            "intake_days": len(eaten)}
