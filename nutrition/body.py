"""Body weight: a smoothed trend and an estimate of daily energy use.

Pure maths, no database and no UI. The idea: over a few weeks, the slope of
your weight says how far your intake was from what you burned. A kilogram of
body weight is taken as ``KCAL_PER_KG``, so

    energy use per day = average logged intake - slope (kg/day) x KCAL_PER_KG

The slope comes from a straight-line fit through the weigh-ins, and its
standard error gives the interval. Daily weight swings a kilogram on water
alone, so the interval is wide until there are a few weeks of weigh-ins.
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


def energy_estimate(weights: list[dict], intake: dict[str, float]) -> dict:
    """Estimated energy use per day over the span of ``weights``.

    ``intake`` maps a day to its logged kcal (fully logged days only). Returns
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
    fit = slope(weights)
    if fit is None:
        return {"ok": False, "reason": "the weigh-ins are all on one day"}
    b, se = fit
    margin = t95(len(weights) - 2) * se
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
