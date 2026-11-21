"""Plan-a-day maths that needs no database (nutrition/planner.py)."""
from __future__ import annotations

from nutrition import planner
from nutrition.nutrients import NUTRIENT_KEYS, NUTRIENTS


def _goals() -> dict:
    keys = ("unhealthy_low", "healthy_low", "ideal", "healthy_high", "unhealthy_high")
    return {n.key: {"enabled": 1, **dict(zip(keys, n.default_thresholds))}
            for n in NUTRIENTS if n.default_thresholds}


def _food(**kw) -> dict:
    return {"id": 1, "name": "Dinner", "serving_grams": 400.0,
            **{k: float(kw.get(k, 0)) for k in NUTRIENT_KEYS}}


def test_a_suggestion_is_at_most_two_portions():
    # An empty day and one balanced dinner: more of it keeps closing the
    # calorie gap, but nobody eats four dinners at once.
    dinner = _food(energy_kcal=150, protein_g=10, carbs_g=18, fat_g=4, fiber_g=3)
    found = planner.suggest({k: 0.0 for k in NUTRIENT_KEYS}, _goals(), [dinner])
    assert found is not None
    assert found.grams <= planner._MAX_SUGGESTED_PORTIONS * dinner["serving_grams"]
