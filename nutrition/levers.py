"""Which foods move your day grade: pure calculations, no database, no UI.

Two questions, both answered from days that were actually logged:

* ``levers``: had you eaten half as much of one food on the days you ate it,
  how much higher (or lower) would your average grade have been? This is
  arithmetic on your own days with the grade's own formula, so it holds
  exactly, for that formula.
* ``companions``: what was your average grade on the days a food appeared,
  against the days it didn't? This is only an association: a food can ride
  along with a kind of day (beer with weekends) without causing its grade.

A "food" here is a product (its variations taken together) and it counts
whether it was eaten on its own or as an ingredient of a meal; the input is
``NutritionDB.expanded_entries``.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import planner
from .nutrients import NUTRIENT_KEYS

MIN_DAYS = 8        # a food must appear on this many days to be judged at all


@dataclass
class Lever:
    name: str
    food_id: int          # one food of the product, for linking to its page
    days: int             # days it was eaten on, within the days considered
    gain: float           # change in the average grade over ALL those days


@dataclass
class Companion:
    name: str
    food_id: int
    days: int
    with_avg: float       # average grade on the days it was eaten
    without_avg: float    # ...and on the other days
    @property
    def diff(self) -> float:
        return self.with_avg - self.without_avg


def by_food(expanded: list[dict]) -> dict[str, dict]:
    """``{product name: {"food_id": id, "days": {day: {nutrient: amount}}}}``
    from the rows of ``NutritionDB.expanded_entries``."""
    out: dict[str, dict] = {}
    for row in expanded:
        food = row["food"]
        name = food.get("group_name") or food["name"]
        entry = out.setdefault(name, {"food_id": food["id"], "days": {}})
        amounts = entry["days"].setdefault(
            row["day"], {k: 0.0 for k in NUTRIENT_KEYS})
        factor = row["grams"] / 100.0
        for k in NUTRIENT_KEYS:
            amounts[k] += (row["per100"][k] or 0.0) * factor
    return out


def levers(day_totals: dict[str, dict], foods: dict[str, dict], goals: dict,
           share: float = 0.5, min_days: int = MIN_DAYS) -> list[Lever]:
    """Per food, the change in the average grade of the days in
    ``day_totals`` if ``share`` of it had been left out on every day it was
    eaten; biggest gain first. Days outside ``day_totals`` are ignored."""
    base = {}
    for day, totals in day_totals.items():
        grade = planner.day_grade(totals, goals)
        if grade is not None:
            base[day] = grade.score
    if not base:
        return []
    found = []
    for name, info in foods.items():
        days = [d for d in info["days"] if d in base]
        if len(days) < min_days:
            continue
        change = 0.0
        for d in days:
            part = info["days"][d]
            less = {k: (day_totals[d].get(k) or 0.0) - share * part[k]
                    for k in NUTRIENT_KEYS}
            change += planner.day_grade(less, goals).score - base[d]
        found.append(Lever(name, info["food_id"], len(days), change / len(base)))
    found.sort(key=lambda lever: (-lever.gain, lever.name))
    return found


def companions(grades: dict[str, float], foods: dict[str, dict],
               min_days: int = MIN_DAYS) -> list[Companion]:
    """Per food, the average grade with and without it; biggest positive
    difference first. A food eaten on (nearly) every day has nothing to be
    compared with and is left out."""
    if not grades:
        return []
    total, count = sum(grades.values()), len(grades)
    # Foods that were eaten on exactly the same days (the ingredients of one
    # meal) say the same thing: one line for all of them, under the name of
    # the first with the number of others.
    same_days: dict[frozenset, list[str]] = {}
    for name, info in foods.items():
        days = frozenset(d for d in info["days"] if d in grades)
        if len(days) >= min_days and count - len(days) >= min_days:
            same_days.setdefault(days, []).append(name)
    found = []
    for days, names in same_days.items():
        names.sort()
        name = names[0] if len(names) == 1 else f"{names[0]} (+{len(names) - 1} eaten with it)"
        with_sum = sum(grades[d] for d in days)
        found.append(Companion(name, foods[names[0]]["food_id"], len(days),
                               with_sum / len(days),
                               (total - with_sum) / (count - len(days))))
    found.sort(key=lambda c: (-c.diff, c.name))
    return found
