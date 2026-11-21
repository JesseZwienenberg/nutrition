""""Did you know?" cards: small, data-driven call-outs surfaced on the
Patterns page, each looking for one specific kind of notable pattern in a
day range (a product that dominates a nutrient, an unusually heavy weekday,
a habitual food, a hidden meal-only ingredient, a big-ticket expense).
Each generator returns at most one Highlight, or None if nothing in the
range clears its "is this actually interesting" bar — so the section can
just skip a generator that has nothing to say instead of forcing dubious
content in front of the user.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from nutrition.core import theme

from .db import NutritionDB, variation_label
from .nutrients import DISPLAY_NUTRIENTS
from .ui import fmt, fmt_price

_DOMINANCE_MIN_SHARE = 0.25   # a product must drive ≥25% of a nutrient to be worth naming
_WEEKDAY_MIN_DEVIATION = 0.15  # a weekday must be ≥15% off the daily average
_WEEKDAY_MIN_DAYS = 3          # ...and have been logged this often, or one odd day decides it
_HABIT_MIN_SHARE = 0.4        # a food must appear on ≥40% of logged days
_HIDDEN_MIN_KCAL = 50         # a meal-only ingredient must add ≥50 kcal to matter
_COST_MIN = 5.0               # a single product must have cost ≥ currency 5 to matter

_WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                  "Saturday", "Sunday"]


@dataclass
class Highlight:
    icon: str
    color: str
    text: str


def _nutrient_dominance(db: NutritionDB, start: str, end: str) -> Highlight | None:
    """The single strongest "this product drives this nutrient" story across
    every tracked nutrient, if any product clears the dominance bar."""
    best = None  # (share, nutrient, food)
    every = db.product_nutrient_breakdowns(start, end, [n.key for n in DISPLAY_NUTRIENTS])
    for n in DISPLAY_NUTRIENTS:
        totals = every[n.key]
        total = sum(v for v in totals.values() if v > 0)
        if total <= 0:
            continue
        fid, amount = max(totals.items(), key=lambda kv: kv[1])
        share = amount / total
        if share < _DOMINANCE_MIN_SHARE:
            continue
        if best is None or share > best[0]:
            best = (share, n, fid)
    if best is None:
        return None
    share, n, fid = best
    food = db.get_food(fid)
    if not food:
        return None
    return Highlight(
        icon="insights", color=n.color,
        text=f'{variation_label(food)} accounts for {share * 100:.0f}% of your '
             f'{n.label.lower()} in this period.')


def _weekday_extreme(db: NutritionDB, start: str, end: str) -> Highlight | None:
    rows = db.daily_totals_range(start, end)
    overall = [r["energy_kcal"] for r in rows if (r["energy_kcal"] or 0) > 0]
    if len(overall) < 7:
        return None
    buckets: list[list[float]] = [[] for _ in range(7)]
    for r in rows:
        if (r["energy_kcal"] or 0) <= 0:
            continue
        buckets[date.fromisoformat(r["day"]).weekday()].append(r["energy_kcal"])
    overall_avg = sum(overall) / len(overall)
    if overall_avg <= 0:
        return None
    best_day, best_ratio = None, 0.0
    for i, bucket in enumerate(buckets):
        if len(bucket) < _WEEKDAY_MIN_DAYS:
            continue
        avg = sum(bucket) / len(bucket)
        ratio = (avg - overall_avg) / overall_avg
        if abs(ratio) > abs(best_ratio):
            best_day, best_ratio = i, ratio
    if best_day is None or abs(best_ratio) < _WEEKDAY_MIN_DEVIATION:
        return None
    direction = "more" if best_ratio > 0 else "less"
    return Highlight(
        icon="calendar_month", color=theme.ACCENT,
        text=f'You eat about {abs(best_ratio) * 100:.0f}% {direction} on '
             f'{_WEEKDAY_NAMES[best_day]}s than your average day.')


def _habit(db: NutritionDB, start: str, end: str) -> Highlight | None:
    summary = db.log_summary(start, end)
    if summary["days"] < 5:
        return None
    counts = db.consumption_counts(start, end)
    if not counts:
        return None
    top = counts[0]
    share = top["times"] / summary["days"]
    if share < _HABIT_MIN_SHARE:
        return None
    kind = "meal" if top["is_meal"] else "food"
    return Highlight(
        icon="repeat", color=theme.PRIMARY,
        text=f'{variation_label(top)} showed up on {top["times"]} of the '
             f'{summary["days"]} days you logged — your most common {kind}.')


def _hidden_ingredient(db: NutritionDB, start: str, end: str) -> Highlight | None:
    """A product that's never logged on its own but quietly adds calories by
    riding along in meals — the "pesto" case."""
    totals = db.product_nutrient_breakdown(start, end, "energy_kcal")
    if not totals:
        return None
    best_food, best_kcal = None, 0.0
    found = db.get_foods(totals)                  # one query, not one per product
    for fid, kcal in totals.items():
        if kcal <= best_kcal:
            continue
        food = found.get(fid)
        if not food or food["is_meal"] or food["standalone"]:
            continue
        best_food, best_kcal = food, kcal
    if best_food is None or best_kcal < _HIDDEN_MIN_KCAL:
        return None
    return Highlight(
        icon="visibility_off", color=theme.CAUTION,
        text=f'{variation_label(best_food)} never gets logged on its own, but '
             f'it\'s quietly added {fmt(best_kcal, "kcal")} kcal via meals in '
             "this period.")


def _priciest_habit(db: NutritionDB, start: str, end: str) -> Highlight | None:
    totals = db.product_cost_breakdown(start, end)
    if not totals:
        return None
    fid, cost = max(totals.items(), key=lambda kv: kv[1])
    if cost < _COST_MIN:
        return None
    food = db.get_food(fid)
    if not food:
        return None
    return Highlight(
        icon="payments", color=theme.GOOD,
        text=f'{variation_label(food)} was your biggest single expense this '
             f'period, at {fmt_price(cost)}.')


_GENERATORS = [_nutrient_dominance, _weekday_extreme, _habit,
              _hidden_ingredient, _priciest_habit]

_MAX_HIGHLIGHTS = 4


def generate(db: NutritionDB, start: str, end: str) -> list[Highlight]:
    highlights = []
    for gen in _GENERATORS:
        h = gen(db, start, end)
        if h:
            highlights.append(h)
    return highlights[:_MAX_HIGHLIGHTS]
