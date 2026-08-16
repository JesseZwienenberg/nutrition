"""Day-planning engine: given the foods you already intend to eat today and
your nutrition goals, suggests one more food at a time to close the gap.

The core idea is a per-nutrient "penalty" — 0 while you're on the healthy
side of ``ideal``, growing toward 1 at the unhealthy edge and beyond,
direction-aware (``min``/``max``/``target``, from each nutrient's own goal
classification). Summing the penalty across every *enabled* goal gives a
single score for "how far this day is from your goals" — lower is better.

Picking the next food is then a greedy search: for every candidate food,
find the amount that minimizes the resulting total penalty (a 1D search,
since a food's contribution to each nutrient is linear in grams and each
nutrient's penalty is a convex function of its value — so the summed
penalty is convex in grams, meaning a single minimum exists), then suggest
whichever food's best amount improves the score the most. Nothing is
suggested once no candidate would meaningfully help, or the plan is already
good enough.
"""
from __future__ import annotations

from dataclasses import dataclass

from .nutrients import NUTRIENTS

_MIN_GRAMS = 5.0          # ignore suggestions that round down to "basically none"
_STOP_IMPROVEMENT = 0.02  # stop once the best candidate barely moves the needle
_GRID_STEPS = 24          # coarse search resolution before refining


def _penalty(value: float, goal: dict) -> float:
    """0 on the healthy side of ``ideal``, 1 at the unhealthy edge, growing
    unbounded past it so a wildly bad value still ranks worse than a mildly
    bad one."""
    ideal = goal["ideal"]
    direction = goal["direction"]
    if direction == "min":
        span = max(ideal - goal["unhealthy_low"], 1e-6)
        return max(0.0, (ideal - value) / span)
    if direction == "max":
        span = max(goal["unhealthy_high"] - ideal, 1e-6)
        return max(0.0, (value - ideal) / span)
    # "target": either side can be bad, each scaled by its own span
    if value < ideal:
        span = max(ideal - goal["unhealthy_low"], 1e-6)
    else:
        span = max(goal["unhealthy_high"] - ideal, 1e-6)
    return abs(value - ideal) / span


def total_penalty(totals: dict[str, float], goals: dict[str, dict]) -> float:
    """Summed penalty across every enabled goal — lower is better, 0 means
    every tracked nutrient is on the healthy side of its ideal."""
    score = 0.0
    for n in NUTRIENTS:
        g = goals.get(n.key)
        if not g or not g["enabled"]:
            continue
        score += _penalty(totals.get(n.key, 0.0), g)
    return score


def plan_totals(items: list[tuple[dict, float]]) -> dict[str, float]:
    """Summed nutrients for a list of (food, grams) pairs."""
    totals = {n.key: 0.0 for n in NUTRIENTS}
    for food, grams in items:
        for n in NUTRIENTS:
            totals[n.key] += (food[n.key] or 0) * grams / 100.0
    return totals


def _totals_with(totals: dict[str, float], food: dict, grams: float) -> dict[str, float]:
    return {n.key: totals.get(n.key, 0.0) + (food[n.key] or 0) * grams / 100.0
           for n in NUTRIENTS}


def _best_grams(totals: dict, goals: dict, food: dict, cap: float) -> float:
    """The amount (0..cap g) of ``food`` that minimizes total_penalty when
    added to ``totals`` — a coarse grid pass to find the neighbourhood, then
    a golden-section-style refine within it."""
    best_g, best_p = 0.0, total_penalty(totals, goals)
    for i in range(1, _GRID_STEPS + 1):
        g = cap * i / _GRID_STEPS
        p = total_penalty(_totals_with(totals, food, g), goals)
        if p < best_p:
            best_p, best_g = p, g
    step = cap / _GRID_STEPS
    lo, hi = max(0.0, best_g - step), min(cap, best_g + step)
    for _ in range(20):
        m1 = lo + (hi - lo) / 3
        m2 = hi - (hi - lo) / 3
        if total_penalty(_totals_with(totals, food, m1), goals) < \
                total_penalty(_totals_with(totals, food, m2), goals):
            hi = m2
        else:
            lo = m1
    return (lo + hi) / 2


@dataclass
class Suggestion:
    food: dict
    grams: float
    improvement: float
    reason: str


def _reason(totals: dict, food: dict, grams: float, goals: dict) -> str:
    """A short, human explanation naming the 1-2 goals this amount helps
    with the most."""
    gains = []
    for n in NUTRIENTS:
        g = goals.get(n.key)
        if not g or not g["enabled"]:
            continue
        before = _penalty(totals.get(n.key, 0.0), g)
        after_value = totals.get(n.key, 0.0) + (food[n.key] or 0) * grams / 100.0
        after = _penalty(after_value, g)
        if before - after > 0.01:
            gains.append((before - after, n.label))
    gains.sort(key=lambda t: t[0], reverse=True)
    names = [label for _, label in gains[:2]]
    if not names:
        return "Fits your goals without pushing anything out of range."
    return f'Helps with {" and ".join(names).lower()}.'


def _calorie_budget_left(totals: dict[str, float], goals: dict[str, dict]) -> bool:
    """False once calories are already at/past the healthy ceiling — fixing
    a lagging nutrient (e.g. fiber) is never worth blowing through the day's
    calorie budget to get there."""
    g = goals.get("energy_kcal")
    if not g or not g["enabled"]:
        return True
    return totals.get("energy_kcal", 0.0) < g["healthy_high"]


def suggest(totals: dict[str, float], goals: dict[str, dict],
           candidates: list[dict]) -> Suggestion | None:
    """The single best next food to add from ``candidates``, or None if
    nothing available would meaningfully improve the plan (including: the
    day's calorie budget is already spent)."""
    if not _calorie_budget_left(totals, goals):
        return None
    base_penalty = total_penalty(totals, goals)
    best: Suggestion | None = None
    for food in candidates:
        # Cap at roughly one normal portion — otherwise the pure-optimizer
        # happily piles a kilogram of one dish onto the plan rather than
        # suggesting a realistic, varied set of foods across rounds.
        cap = min(max(float(food.get("serving_grams") or 100), 50.0), 400.0)
        grams = _best_grams(totals, goals, food, cap)
        if grams < _MIN_GRAMS:
            continue
        grams = round(grams / 5) * 5
        penalty = total_penalty(_totals_with(totals, food, grams), goals)
        improvement = base_penalty - penalty
        if best is None or improvement > best.improvement:
            best = Suggestion(food=food, grams=grams, improvement=improvement,
                              reason=_reason(totals, food, grams, goals))
    if best and best.improvement > _STOP_IMPROVEMENT:
        return best
    return None
